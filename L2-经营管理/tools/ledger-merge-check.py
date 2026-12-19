#!/usr/bin/env python3
"""台账合并判据（TSK-DEL-0524 AC⑤）：并发按字段判，不按"有没有两个人写"判。

真源口径（VP 2026-11-27 02:04 反向要求）：
  · 「发现并发」是**告警**，「丢失更新」才是**失败**。
  · 唯一失败态 = 后写的**覆盖**了先写的（某个字段变了，但没有任何留痕记录这次变更）。
  · 两个不同 sid 都写过同一 key ⇒ 记 warn，不改 rc、不阻断写入（append-only 的目的就是允许历史共存）。

用法：
  python3 tools/ledger-merge-check.py --task TSK-DEL-0524
  python3 tools/ledger-merge-check.py --registry /tmp/x.jsonl --all
  python3 tools/ledger-merge-check.py --task X --mutate   # 反例：把判据换成"有人并发就失败"

自报不判什么：
  ①不判"谁先谁后"的时钟正确性（系统时钟不判）
  ①'不判单写者连续改写（无并发 ⇒ 不是并发议题）；不判无 by_session 的历史行（只计 unjudged_pairs）
  ①''不判 note/correction/ruling/ts/gate_applied/prev_status/stale_*/reactivate_hint（非判断输入，且多为状态机临时字段）
  ②不判语义对错（只判"字段变了有没有留痕"）
  ③不判 append-only 行数（行数是 append_row 的事）
  ④不判"该不该并发写"（那是流程，不是本判据）
"""

import json, os, sys, re
# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
#
# ★★ 2026-11-29T02:4x 实测：arch 的 `022fce78`（01:55）给本文件加了上面这 3 行，
#    而 `_test-ledger-merge-rc.py` 的**变异体是复制到 tools/tmpXXXX/ 下再跑的**
#    ⇒ `sys.path[0]` 是那个临时目录 ⇒ `ModuleNotFoundError: No module named 'usage_rc'` ⇒ **rc=1**。
#    后果：判据件的 7 条断言从"证伪坏实现"退化成"证明复制失败"，而它们报的是 rc=1（看起来像"坏实现变红了"）。
#    修法不放在测试里（任何复制都会踩），放在这里：**向上找 usage_rc.py 所在目录，不信任 __file__ 的同级**。
import os as _rc64_os, sys as _rc64_sys
_rc64_here = _rc64_os.path.dirname(_rc64_os.path.abspath(__file__))
_rc64_dir = _rc64_here
for _ in range(6):
    if _rc64_os.path.exists(_rc64_os.path.join(_rc64_dir, "usage_rc.py")):
        break
    _rc64_dir = _rc64_os.path.dirname(_rc64_dir)
_rc64_sys.path.insert(0, _rc64_dir)
try:
    from usage_rc import UsageParser as _UP  # noqa: E402
except ImportError:                     # 工具被复制到仓库外（判据件里有这一路：/tmp 副本）
    import argparse as _rc64_ap

    class _UP(_rc64_ap.ArgumentParser):  # type: ignore[no-redef]
        """退化实现：仓库外取不到 usage_rc 时仍要能跑（rc 语义退化为 argparse 默认 2）。
        ★ 退化必须**不静默**：外部调用方读到 2 时要能分辨"用法错"与"判据失效"。"""

# 豁免界（VP 2026-11-27 04:29 裁决）：by_session 是"这一行是哪个会话写的"，
# 历史行写入时没记 ⇒ 该信息不存在 ⇒ 回填 = 造假 ⇒ **永久豁免、不回填**。
# 但豁免必须可判、有界、不漂：
#   ①显式（读取侧能区分"历史豁免"与"脏数据"）②新行不得缺（界后缺 ⇒ 红）③有界（界=by_session 生效的那个 commit）
BOUNDARY_COMMIT = os.environ.get("MERGE_BOUNDARY_COMMIT") or "832ac094"   # TSK-DEL-0524 第四批 actor 反查
# 界后缺口白名单（三要素同 C6：范围/总量/复核时点）。不是"放过"，是"已识别的历史缺口"：
# 界 832ac094 只修了 status/assign 路径，note 等其余路径直到 05:0x 才补留痕 ⇒ 中间这十几行
# 写入时确实无处记 sid。它们必须被**列出**、有**复核时点**，且不在名单里的新缺失一律判红。
# ★ 2026-11-29T04:45（我这件自己踩的）：
#   原来用 `dirname(dirname(__file__))` 推仓库根 —— 只有"本件正好躺在 tools/ 下"时才成立。
#   一旦本件被**复制到 tools/ 的子目录里**跑（变异测试就是这么干的：`m-M1.py`），
#   推出的根就变成 `tools/` ⇒ 证据被写进 `tools/reports/evidence/…`，
#   而真判据读的是仓库根那份 ⇒ **两边各看各的**：一个"看起来写了"，一个"看起来没有"。
#   实证：`tools/reports/evidence/TSK-DEL-0524/post-boundary-missing-unexpected.jsonl`（04:22:50 生成）
#        与 `tools/tmpi2itjndo/m-M1.py`（02:34）—— 一个写进仓库的子目录，一个就是那个变异体。
#   ⇒ 改用 git 定位仓库根：**位置无关**，放在哪一层都对。
def _repo_root():
    import subprocess as _sp
    try:
        r = _sp.run(["git", "-C", os.path.dirname(os.path.abspath(__file__)), "rev-parse",
                     "--show-toplevel"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except Exception:
        pass
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


ROOT_DIR = os.environ.get("MERGE_ROOT") or _repo_root()

GAP_ALLOWLIST = os.environ.get("MERGE_GAP_ALLOWLIST") or os.path.join(
    ROOT_DIR, "reports/evidence/TSK-DEL-0524/post-boundary-gaps.json")


UNEXPECTED_DETAIL = os.environ.get("MERGE_UNEXPECTED_DETAIL") or os.path.join(
    ROOT_DIR, "reports/evidence/TSK-DEL-0524/post-boundary-missing-unexpected.jsonl")


def gap_allowlist():
    try:
        d = json.load(open(GAP_ALLOWLIST, encoding="utf-8"))
        return d
    except Exception:
        return {}
_BOUNDARY_TS_CACHE = []


def boundary_ts():
    """豁免界的时刻：取该 commit 的提交时间（现算，不写死）。解析失败返回空串 ⇒ 全部按历史豁免处理。"""
    if _BOUNDARY_TS_CACHE:
        return _BOUNDARY_TS_CACHE[0]
    import subprocess
    try:
        r = subprocess.run(["git", "-C", os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "log", "-1", "--format=%cI", BOUNDARY_COMMIT],
                           capture_output=True, text=True, timeout=20)
        ts = r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        ts = ""
    _BOUNDARY_TS_CACHE.append(ts)
    return ts


REG = os.environ.get("TASK_REGISTRY") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data/task-registry.jsonl")

# 判据作用域（AC⑤ 只对"判断输入"判，不对全字段判 —— 全字段判会 992/1194 全红，信噪比=0）
JUDGED_FIELDS = ("status", "owner_seat", "acceptance_criteria", "test_cases",
                 "test_cases_ts", "cases_checked", "agreements")

# 变更留痕的认定口径： истории 里出现这些键之一，且取值与本字段相关，才算"记过"
# 说得更机械：changed 列表含字段名 / action 是 field_update / 有 amend.changes / ac_versions 记了 AC
def _recorded(row, field, prev_val, cur_val):
    hist = [h for h in (row.get("change_history") or []) if isinstance(h, dict)]
    for h in hist:
        ch = h.get("changed")
        if isinstance(ch, list) and field in ch:
            return True
        if h.get("action") == "field_update" and field in (ch or []):
            return True
        # status / owner 有专属 action 形态（from/to、assign.to），不写 changed 列表；
        # 但要求 to 逐字等于本次的值 —— 否则"记过"就成了万能免罪符
        if field == "status" and h.get("action") == "status_change" \
                and str(h.get("to")) == str(cur_val):
            return True
        if field == "owner_seat" and h.get("action") == "assign" \
                and str(h.get("to")) == str(cur_val):
            return True
    if field in ("acceptance_criteria", "test_cases", "test_cases_ts"):
        if row.get("ac_versions") or row.get("amend") or row.get("change_history"):
            am = row.get("amend") or {}
            for c in (am.get("changes") or []):
                if field.split("_")[0] in str(c):
                    return True
            for h in hist:
                if h.get("action") == "intent_changed":
                    return True
    am = row.get("amend") or {}
    for c in (am.get("changes") or []):
        if str(field) in str(c):
            return True
    return False


def _norm_sid(s):
    """写者归一：**"写者不明"必须等于 "(none)"，不许被当成"另一个并发写者"**。

    ★ 陈方瑟 2026-11-28 14:2x 实测（TSK-DEL-0406）：台账里存在字面量 `unknown:<none>`，
      而旧守卫只检 `"(none)" in (wa, wb)` —— 尖括号 vs 圆括号 ⇒ 没命中 ⇒
      凭空造出一条"两个写者并发"的假象，并据此报出丢失更新（假阳性）。
    ★ 口径：`unknown:` 前缀、`<none>`、空串、`(none)` 一律归为"(none)"；只有真 sid 才算写者。
    """
    t = str(s or "").strip()
    if not t or t == "(none)" or t.startswith("unknown") or "<none>" in t:
        return "(none)"
    return t


def _writer(row):
    """这一行是谁写的：取该行 change_history 末条的 by_session；没有则 "(none)"。"""
    for h in reversed([x for x in (row.get("change_history") or []) if isinstance(x, dict)]):
        if h.get("by_session"):
            return _norm_sid(h["by_session"])
    return "(none)"


def check_task(rows):
    """rows = 同一 id 的全部行（按落库顺序）。返回 dict。

    只判**并发写者之间的覆盖**：相邻两行由**不同 sid** 写、且判断输入字段变了却没留痕 ⇒ 丢失更新。
    同一写者的连续改写不判（那是"通用留痕"议题，不是并发议题）；无 sid 的历史行不判只计数。
    """
    tid = rows[0].get("id")
    lost = []
    backfill = []   # ★ 见下方 prev 为空的分支：从"没有"到"有"是**首次填充**，不是覆盖
    unjudged = 0
    for prev, cur in zip(rows, rows[1:]):
        wa, wb = _writer(prev), _writer(cur)
        if "(none)" in (wa, wb) or wa == wb:
            unjudged += 1
            continue
        for k in JUDGED_FIELDS:
            if k not in prev and k not in cur:
                continue
            pv, cv = prev.get(k), cur.get(k)
            if k not in cur:
                if pv not in (None, "", [], {}):
                    lost.append({"field": k, "kind": "dropped", "by": wb,
                                 "prev": str(pv)[:60], "cur": None, "row_ts": cur.get("updated_ts")})
                continue
            # ★ 陈方瑟 2026-11-28 14:2x 实测（TSK-DEL-0599）：prev 侧缺该键或为 None/空容器、
            #   cur 侧有值 ⇒ 这是**首次填充（从无到有）**，没有任何值被覆盖 ⇒ 不能叫"丢失更新"。
            #   旧实现用 `prev.get(k)` 取到 None 后照常比较 ⇒ 把"没有"当成"一个值"，
            #   与注释里刚修 `lost: []` 那一面是同一个错的**反向**（那一面把空当问题，这一面把空当值）。
            if (k not in prev or pv in (None, "", [], {})) and cv not in (None, "", [], {}):
                backfill.append({"field": k, "kind": "backfill", "by": wb,
                                 "prev": None, "cur": str(cv)[:60], "row_ts": cur.get("updated_ts")})
                continue
            if cv != pv and not _recorded(cur, k, pv, cv):
                lost.append({"field": k, "kind": "changed_without_record", "by": wb,
                             "prev": str(pv)[:60], "cur": str(cv)[:60],
                             "row_ts": cur.get("updated_ts")})
    sids = []
    for r in rows:
        for h in (r.get("change_history") or []):
            if isinstance(h, dict) and h.get("by_session"):
                if h["by_session"] not in sids:
                    sids.append(h["by_session"])
    pairs = max(len(rows) - 1, 0)
    return {"id": tid, "rows": len(rows), "lost": lost, "backfill": backfill, "unjudged_pairs": unjudged,
            "coverage": {"pairs": pairs, "judged": pairs - unjudged, "skipped_no_sid_or_same_writer": unjudged},
            "warn_concurrent_sids": sids if len(sids) > 1 else [],
            "ok": not lost}


def main():
    ap = _UP()
    ap.add_argument("--registry", default=REG)
    ap.add_argument("--task")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--mutate", action="store_true",
                    help="反例模式：把失败态换成「有并发就算失败」⇒ 健康行为被误报，必须红")
    a = ap.parse_args()

    # ★★★ 陈方瑟 2026-11-29T02:39 §二（她复跑我在"复制到 tools/tmpXXXX/"的原场景，仍然崩）：
    #   `REG` 由 `__file__` 推出 ⇒ 复制到别处后 ROOT 变成 `tools/` ⇒ 台账路径 `tools/data/…` 不存在 ⇒
    #   **FileNotFoundError traceback**。她说得对：**traceback 与"被判对象坏了"在输出上完全同形** ——
    #   判据件的红**依旧不区分"实现坏了"与"找不到输入"**，只是坏法从 import 换成了找数据。
    #   ⇒ 找不到台账 **不作 traceback**，打 `E_ROOT_NOT_FOUND` + **rc=2（作废，不绿不红）**，
    #     并把"我按哪个根推出来的"一起印出来（这样复制走的人立刻看到是自己站错了位置）。
    if not os.path.exists(a.registry):
        print(json.dumps({"ok": False, "code": "E_ROOT_NOT_FOUND", "rc": 2,
                          "registry": a.registry,
                          "root_derived_from": os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "why": "台账不存在：本件按 __file__ 推根 ⇒ 复制到别处后根会错位。"
                                 "这不是『被判对象坏了』，是『我找不到输入』 ⇒ 作废（2），不许 traceback。",
                          "fix": "显式给 --registry 或 TASK_REGISTRY=<真实台账路径>"}, ensure_ascii=False))
        return 2
    rows = {}
    for line in open(a.registry, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("id"):
            rows.setdefault(d["id"], []).append(d)

    # ① 显式豁免：现算"无 by_session 的历史行"，不写死 7604
    # ★★ 这个列表必须在 closure 之前初始化：我第一版把它留在后面，于是"恒等式不成立"这条分支
    #   引用未定义变量 ⇒ **异常退出**。而正常台账上恒等式成立、分支不执行 ⇒ 谁也不会发现。
    #   是**二阶变异**（忘掉 post）把那行打出来的 —— 「判据件崩了与判据件红了在只看 rc 的报表上同形」，
    #   这次是"崩了"藏在"恒真"后面。变异不只是证明判据有效，它还负责**走到平时走不到的路**。
    global_warnings = []
    _bt = boundary_ts()
    legacy_without_sid = 0
    post_boundary_missing = []
    # ★★★ 陈方瑟 2026-11-29T02:43 §三：`_t = updated_ts or created_ts`；`if not _t or _t < _bt: legacy`
    #   ⇒ **"两个时间戳都缺"的行被算进 legacy**，而 legacy 的语义是 VP 04:29 裁的
    #   「永久豁免、不回填」。实测 **31 行**两个时间戳都缺（BL-04-tools-ci / TSK-DEC-0007/0034/0035/0041 …）。
    #   后果：将来出现一行「界后新写但没打时间戳」，它会被**永久豁免，且再没有人会去看它**。
    #   ⇒ 按她的一贯口径（失败与缺席必须两格）拆三格：
    #      legacy_ts_before_boundary（真历史，豁免）｜ts_missing_unjudgeable（算不出时刻：不豁免、不判红、单列）
    #      ｜post_boundary_missing（判得出且界后）
    #   「算不出来」不能与「界前」共用一格 —— 一合并，它就永远是历史上的一行。
    legacy_ts_before = 0
    ts_missing_unjudgeable = []
    # ★★★ 陈方瑟 2026-11-29T04:46 §二：`_t < _bt` 是**字符串比较**，而它今天之所以对，
    #   靠的是一个**没被断言的前提**：所有时间戳 offset ⊆ {naive, +08:00}。只有这样才能"字典序 == 时序"。
    #   反例形状（今天不存在，但没有东西拦着）：`2026-11-26T20:00:00-05:00` 实为 11-27T09:00+08（**界后**），
    #   而字符串比较 `"2026-11-26T20:00:00-05:00" < "2026-11-27T00:29:37+08:00"` ⇒ **True** ⇒ 判成 legacy ⇒
    #   **一行界后缺 sid 被数进"界前遗留"，不报错、不警告**。
    #   ⇒ 判据：**判据依赖的写入端不变量必须被断言**。不合法的 offset ⇒ 拒绝出结论（E_TS_OFFSET_UNSUPPORTED）。
    #   ★ 实测第一版就把 449 行 `+0800`（无冒号）判成"不支持" —— 而它与 `+08:00` 是**同一个偏移**，
    #     混排时字典序仍然等价于时序（秒前缀先决，同瞬间才比到后缀）。所以按**偏移分钟数**判，不按字符串判：
    #     naive（无偏移）/ +480 分钟（=+08:00，含 +0800）合法；其余（Z / -05:00 / +09:00）一律不支持。
    _OFF_OK_MIN = {None, 480}
    _off_kinds = {}
    _off_bad = []

    def _offset_of(t):
        m = re.search(r"(Z|[+-]\d{2}:?\d{2})$", t.strip())
        return m.group(1) if m else ""

    def _offset_min(t):
        z = _offset_of(t)
        if not z:
            return None
        if z == "Z":
            return 0
        sign = -1 if z[0] == "-" else 1
        hh, mm = z[1:].replace(":", "")[:2], z[1:].replace(":", "")[2:4]
        try:
            return sign * (int(hh) * 60 + int(mm))
        except ValueError:
            return 9999
    for _tid, _rs in rows.items():
        for _r in _rs:
            # by_session 落在 change_history 末条（行级没有该字段）⇒ 按"最后一条留痕带不带 sid"判
            _hist = [x for x in (_r.get("change_history") or []) if isinstance(x, dict)]
            _sid = (_hist[-1].get("by_session") if _hist else "") or _r.get("by_session") or ""
            if str(_sid).strip():
                continue
            _t = str(_r.get("updated_ts") or _r.get("created_ts") or "")
            if _t.strip():
                _off = _offset_of(_t)
                _off_kinds[_off or "(naive)"] = _off_kinds.get(_off or "(naive)", 0) + 1
                if _offset_min(_t) not in _OFF_OK_MIN:
                    _off_bad.append({"id": _tid, "ts": _t, "offset": _off})
            if not _t.strip():
                # 算不出时刻 ⇒ 既不豁免也不判红；单列并计入全台账级告警（rc=23）
                ts_missing_unjudgeable.append({"id": _tid})
                legacy_without_sid += 1
            elif (not _bt) or _t < _bt:
                legacy_ts_before += 1
                legacy_without_sid += 1
            else:
                post_boundary_missing.append({"id": _tid, "ts": _t})

    # ★★★ 陈方瑟 2026-11-29T05:02：拆格正确的机械证明 = `legacy + ts_missing + post == 缺 sid 行总数`。
    #   「拆格时最容易发生的事就是顺手丢几十行，而丢完之后每一格都看起来正常」——
    #   所以这个总数**不能**由上面那三个计数器相加得到，必须是**第二遍独立数**（同 `wc -l` 的角色）。
    _miss2 = 0
    for _rs2 in rows.values():
        for _r2 in _rs2:
            _h2 = [x for x in (_r2.get("change_history") or []) if isinstance(x, dict)]
            _s2 = (_h2[-1].get("by_session") if _h2 else "") or _r2.get("by_session") or ""
            if not str(_s2).strip():
                _miss2 += 1
    _sum3 = legacy_ts_before + len(ts_missing_unjudgeable) + len(post_boundary_missing)
    sid_closure = {"legacy_ts_before_boundary": legacy_ts_before,
                   "ts_missing_unjudgeable": len(ts_missing_unjudgeable),
                   "post_boundary_missing": len(post_boundary_missing),
                   "sum_of_three": _sum3,
                   "missing_sid_total_independent": _miss2,
                   "holds": _sum3 == _miss2,
                   "why": "三格之和必须等于独立数出的『缺 sid 行总数』；不等 ⇒ 拆格丢了/挪了行，"
                          "而每一格单独看都正常"}
    if not sid_closure["holds"]:
        global_warnings.append({"kind": "sid_closure_broken", "code": "E_SID_CLOSURE_BROKEN",
                                "sum_of_three": _sum3, "independent_total": _miss2,
                                "delta": _miss2 - _sum3,
                                "why": "拆格恒等式不成立 ⇒ 三格分档丢行或挪行；此时 legacy/post 的数**不可引用**"})

    targets = [a.task] if a.task else list(rows)
    res = []
    for tid in targets:
        if tid in rows:
            res.append(check_task(rows[tid]))

    if a.mutate:
        # 反例：错误口径 = 「同一 key 被两个 sid 写过 ⇒ 失败」
        bad = [r for r in res if r["warn_concurrent_sids"]]
        print(json.dumps({"ok": not bad, "wrong_criterion": "concurrent_writes_fail",
                          "count": len(bad)}, ensure_ascii=False))
        return 0 if not bad else 20

    # ★ 陈方瑟 2026-11-28 13:24 实测三个缺陷，逐个修：
    #   ① 全局项原先被 append 进 **per-card 的 fail** ⇒ 每张卡都红（0504/0632/0635 全 rc=20），
    #      而它的 lost 恒为 [] ⇒ **rc=20 不再表示"这张卡丢了更新"**，红失去信号价值；
    #      rc=21（覆盖率不足）因此**在真台账上不可达**（fail 恒非空）。
    #   ② `lost: []`（空列表）进了 fail ⇒ "空容器被当成有问题"（与"缺失被当成一个值"同一族的反向）。
    #   ③ pairs=0 ⇒ NO_PAIRS ⇒ 落回 return 0 ⇒ **"没测到"与"绿"同码**。
    #   修法：判失败的依据改成**真的有丢更新**；全局项单列 global_warnings + 独立码 23。
    fail = [r for r in res if not r["ok"] or any(r.get("lost") or [])]
    if not _bt:
        # ★ 实测教训（2026-11-28 14:2x）：把本工具复制到 /tmp 再跑时，
        #   ROOT 由 __file__ 推出 ⇒ git 在 /tmp 里解析不到边界 ⇒ post_boundary_missing 恒空
        #   ⇒ 全局告警消失而 rc 照样返回 ⇒ **"判据没生效"与"没有告警"在输出上同形**。
        # 2026-11-28 15:1x：人类可读行走 stderr —— 机器消费者只解析 stdout 的 JSON。
        # 事故：fixture-merge.py 对 stdout 直接 json.loads ⇒ 覆盖率那行插在前面就 JSONDecodeError，
        # 判据当场变'跑不了'（不是变红）。混合输出的工具无法被判据稳定消费。
        print("[merge-check] ⚠ 边界提交解析失败（boundary=%s）⇒ 全部无 by_session 行按历史豁免，"
              "界后缺失检测**本次不生效**" % BOUNDARY_COMMIT, file=sys.stderr)
    _gap = gap_allowlist()
    _allowed = set(_gap.get("ids") or [])
    # digest 自校验：清单被改过 ⇒ 读者立刻知道（"不带 digest 的挂账清单，第二次被读时就已经是谣言"）
    _gap_digest_ok = None
    _gap_digest_bad = False
    if _gap.get("digest"):
        import hashlib as _hl
        _want = _gap["digest"].split(":")[-1]
        _got = _hl.sha256("\n".join(sorted(_gap.get("ids") or [])).encode()).hexdigest()[:32]
        _gap_digest_ok = (_want == _got)
        if not _gap_digest_ok:
            _gap_digest_bad = True
    _unexpected = [x for x in post_boundary_missing if x["id"] not in _allowed]
    # （初始化已提前到 closure 之前：否则 `sid_closure_broken` 分支会 UnboundLocalError —— 见下）

    # ★★ 陈方瑟 2026-11-29T02:43 §三 的收口：`ts_missing_unjudgeable` 不能只进 payload ——
    #   她说「计入 rc=23 全台账级告警」。理由：只写字段等于"给了数不给判"，而 23 的定义正是
    #   「全台账级告警（不属于本卡）」⇒ 时间戳缺失让**分母不可信**，一条都不该被当成合规。
    # ★ 不合法的 offset ⇒ 拒绝出结论：`_t < _bt` 的字典序前提不成立，三格分档全部不可信。
    if _off_bad:
        global_warnings.append({"kind": "ts_offset_unsupported", "n": len(_off_bad),
                                "code": "E_TS_OFFSET_UNSUPPORTED",
                                "offsets": sorted(set(x["offset"] for x in _off_bad)),
                                "sample": [x["id"] for x in _off_bad[:5]],
                                "why": "字符串比较 `t < boundary` 只有在 offset ⊆ {naive, +08:00} 时才等价于时序；"
                                       "否则界后行会被判成界前（不报错、不警告）"})
    if ts_missing_unjudgeable:
        global_warnings.append({"kind": "ts_missing_unjudgeable",
                                "n": len(ts_missing_unjudgeable),
                                "sample": [x["id"] for x in ts_missing_unjudgeable[:5]],
                                "why": "两个时间戳都缺 ⇒ 既不能证明界前（豁免）也不能证明界后（判红）；"
                                       "与界前共用一格就等于永久豁免（陈方瑟 02:43 §三）"})
    # ★ 2026-11-28 15:2x：VP 04:29 裁决第②条是「界后缺 by_session 且不在名单 ⇒ **红**」，
    #   但本工具后来只把它当 global_warnings（rc 靠 coverage 给 21/22）⇒ 判据 F 当场变红（fixture-merge 实测）。
    #   收窄到"本次判的卡自己的行"：卡自己的行缺 ⇒ 硬失败（20 族）；别人的行 ⇒ 仍只告警（不背别人的账）。
    _card_ids = {r["id"] for r in res}
    _mine_unexpected = [x for x in _unexpected if x["id"] in _card_ids]
    if _mine_unexpected:
        fail.append({"id": _mine_unexpected[0]["id"], "rows": None,
                     "kind": "post_boundary_missing_by_session",
                     "lost": [{"field": "by_session", "kind": "missing_in_new_row",
                               "detail": x.get("ts") or x.get("updated_ts") or ""} for x in _mine_unexpected[:5]],
                     "note": "界后新行缺 by_session 且不在已识别缺口名单 ⇒ 归因不可核（VP 04:29 裁决第②条）"})
    # ★★ 陈方瑟 2026-11-29T01:29：**报表点名 1 张卡、明细列 5 行、1055 行静默消失**。
    #   我上一版信里说"3 张没被点名" —— 那是**我手看的那几张**，而本工具自己的计数器是 1060 行。
    #   两个数在报表上看起来没有区别，所以：全量落成明细文件，正文只引用"全量见 <文件>（N 行）"。
    #   这一步不改任何判据语义，只是不再丢人。
    _detail_n = 0
    if _unexpected:
        try:
            os.makedirs(os.path.dirname(UNEXPECTED_DETAIL), exist_ok=True)
            with open(UNEXPECTED_DETAIL, "w", encoding="utf-8") as _f:
                _hdr = {"_meta": True, "n": len(_unexpected), "boundary_commit": BOUNDARY_COMMIT,
                        "boundary_ts": _bt or "", "generated_at": "",
                        "allowlist_path": GAP_ALLOWLIST,
                        "criterion": "updated_ts >= boundary_ts 且 change_history 末条无 by_session 且 id 不在白名单"}
                import datetime as _dt
                _hdr["generated_at"] = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
                _f.write(json.dumps(_hdr, ensure_ascii=False) + "\n")
                for _x in _unexpected:
                    _f.write(json.dumps({"id": _x["id"], "ts": _x.get("ts") or ""}, ensure_ascii=False) + "\n")
            _detail_n = len(_unexpected)
        except Exception as _e:
            print("[merge-check] ⚠ 未挂账明细落盘失败：%s ⇒ 只报计数，读者拿不到全量" % _e, file=sys.stderr)

    if _unexpected:
        # 不属于本卡的全局项：不进 fail，单列；并显式标 scope，免得读者以为 sample 里的 id 是这张卡的行。
        global_warnings.append({"id": "<post-boundary-missing-by_session>", "scope": "global",
                                "lost": [], "applies_to_this_card": False,
                                "note": "界后新增行缺 by_session 且不在已识别缺口名单内；"
                                        "**这是全台账级告警，不属于本卡的丢失**",
                                "sample": _unexpected[:5],
                                "sample_n": len(_unexpected) if len(_unexpected) <= 5 else 5,
                                "total_n": len(_unexpected),
                                "full_detail_file": (os.path.relpath(UNEXPECTED_DETAIL, os.path.dirname(os.path.dirname(
                                    os.path.abspath(__file__)))) if _detail_n else ""),
                                "note_reader": "sample 只是前 5 行；**总数见 total_n，全量见 full_detail_file**",
                                "distinct_ids_n": len({x["id"] for x in _unexpected})})
    if _gap_digest_bad:
        global_warnings.append({"id": "<gap-allowlist-digest-mismatch>", "scope": "global", "lost": [],
                                "applies_to_this_card": False,
                                "note": "界后缺口的白名单 digest 与 ids 不符 ⇒ 清单被改过，"
                                        "'已识别缺口'这个前提不成立（不带 digest 的挂账清单，第二次被读时就是谣言）",
                                "path": GAP_ALLOWLIST})
    warn = [r for r in res if r["warn_concurrent_sids"]]
    cov = {"pairs": sum(r["coverage"]["pairs"] for r in res),
           "judged": sum(r["coverage"]["judged"] for r in res),
           "skipped": sum(r["coverage"]["skipped_no_sid_or_same_writer"] for r in res)}
    # ★ 陈方瑟 2026-11-28 12:30 第二节：**覆盖率从来没作为主指标报出来**。
    #   0646 实测 pairs 4 / judged 1 / skipped 3 ⇒ 覆盖率 25%，
    #   而报表第一眼看到的是 green:false / lost — 读者会以为"判了 4 对、丢了 2 条"，
    #   实际是"判了 1 对，另 3 对根本没判（同写者）"。
    #   她的判词：**`green=true` 的真实含义是「被判定过的那部分没丢更新」，不是「所有变更都对得上」**
    #   —— "跳过太多"与"没问题"在 green 字段上同形，与今晚那条 0≠绿 是同一条。
    cov["rate"] = round(cov["judged"] / cov["pairs"], 4) if cov["pairs"] else 0.0
    # 阈值 0.5：她的原话是"例如 judged/pairs < 0.5 ⇒ 判据未生效"。
    #   取 0.5 而不是更高，是因为**单写者连续改写是默认情形**（一个人改自己的卡），
    #   阈值太紧会让绝大多数卡都红，红就不再是信号（她上午那条"别把 INFO 整体转红"）。
    cov["verdict"] = ("COVERED" if cov["rate"] >= 0.5 else "E_UNVERIFIED") if cov["pairs"] else "NO_PAIRS"
    # 人类可读行走 stderr：机器消费者只解析 stdout 的 JSON（fixture-merge 曾因混合输出 JSONDecodeError）
    print("[merge-check] 覆盖率 %d/%d = %.0f%%（跳过 %d：同写者连续改写或无 by_session）"
          % (cov["judged"], cov["pairs"], cov["rate"] * 100, cov["skipped"]), file=sys.stderr)
    if cov["verdict"] == "E_UNVERIFIED":
        print("[merge-check] ⚠ E_UNVERIFIED（判据未生效）：只判了 %d/%d 对 —— "
              "**这不是绿**，是这条判据对最常见的单写者改写场景不判" % (cov["judged"], cov["pairs"]),
              file=sys.stderr)
    print(json.dumps({
        "ok": not fail,
        # ★★★ 陈方瑟 2026-11-29T02:43 §五：payload 里**没有台账分母、也没有测量时刻** ⇒
        #   "数过期"在机器侧无人喊（人读报表还能看一眼，机器不会）。她的判词我立正本：
        #   **数旁边不写时刻，就会在发出后立刻过期。**
        "ledger_rows": sum(len(v) for v in rows.values()),
        "ledger_cards": len(rows),
        "measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
        "checked": len(res),
        "lost_updates": fail[:5],
        # ★ 分类结果必须外显（陈方瑟 2026-11-28 14:2x）：把"首次填充"判成 backfill 而不报出来，
        #   等于把一条被解释掉的红藏进内部变量 —— 读者只看到 lost=[] 却不知道"为什么这次没有"。
        "backfill": [{"id": r["id"], "n": len(r.get("backfill") or []),
                      "fields": sorted({b["field"] for b in (r.get("backfill") or [])})}
                     for r in res if r.get("backfill")][:5],
        "backfill_n": sum(len(r.get("backfill") or []) for r in res),
        "global_warnings": global_warnings[:5],
        "concurrent_warn": [{"id": r["id"], "sids": r["warn_concurrent_sids"]} for r in warn[:5]],
        "coverage": cov,
        "exempt": {
            "basis": "VP 2026-11-27 04:29 裁决：by_session 历史缺失=永久豁免、不回填（回填=伪造）",
            "boundary_commit": BOUNDARY_COMMIT,
            "boundary_ts": _bt or "(解析失败⇒全部按历史豁免)",
            # ★ 陈方瑟 2026-11-29T02:43 §三：三格必须分开成字段，否则"算不出时刻"与"界前历史"同格 ⇒
            #   前者被后者**永久豁免**。legacy_rows_without_by_session 保留为兼容（= 界前 + 不可判）。
            "legacy_ts_before_boundary": legacy_ts_before,
            "sid_closure": sid_closure,
            "ts_offset_kinds": dict(_off_kinds),
            "ts_offset_unsupported": {"n": len(_off_bad), "code": ("E_TS_OFFSET_UNSUPPORTED" if _off_bad else None),
                                      "allowed": ["(naive)", "+08:00", "+0800"],
                                      "sample": [x["id"] for x in _off_bad[:5]],
                                      "counts_untrusted": bool(_off_bad)},
            "ts_missing_unjudgeable": len(ts_missing_unjudgeable),
            "ts_missing_unjudgeable_why": "两个时间戳都缺 ⇒ 既不能证明界前（豁免），也不能证明界后（判红）；"
                                          "单列且计入 ledger 级告警（rc=23），**不算合规**。",
            "ts_missing_unjudgeable_sample": [x["id"] for x in ts_missing_unjudgeable[:8]],
            "legacy_rows_without_by_session": legacy_without_sid,
            "post_boundary_missing_n": len(post_boundary_missing),
            "post_boundary_missing_known": len(post_boundary_missing) - len(_unexpected),
            # ★ §四：known 是**行**，白名单是 **id** —— 两个数必须同屏，否则 22 会被读成"22 个 id"
            "allowed_ids_n": len(_allowed),
            "known_rows_vs_allowed_ids": "%d 行 = %d 个 id（同屏，勿把一个读成另一个）"
                                          % (len(post_boundary_missing) - len(_unexpected), len(_allowed)),
            "post_boundary_missing_unexpected": len(_unexpected),
            "post_boundary_missing_unexpected_distinct_ids": len({x["id"] for x in _unexpected}),
            "post_boundary_missing_unexpected_detail_file": (os.path.relpath(UNEXPECTED_DETAIL, os.path.dirname(
                os.path.dirname(os.path.abspath(__file__)))) if _detail_n else ""),
            # ★ 陈方瑟 2026-11-29T01:29：白名单三件事必须外显
            #   ① 无 digest ⇒ 第二次被读时无法证明自己没被改过（"不带 digest 的挂账清单，第二次被读时就是谣言"）
            #   ② `review_at` 写在将来（2026-12-11）= 一张自我认证的欠条 ⇒ 改名 `review_due`，且**单独计数**
            #   ③ `review_due` 只能表示"欠着"，复核过必须另有 `reviewed_at + review_conclusion`
            "gap_allowlist": {"path": GAP_ALLOWLIST,
                              "range": _gap.get("range", ""),
                              "n_ids": len(_gap.get("ids") or []),
                              "digest": _gap.get("digest") or "(无 digest ⇒ 无法证明未被改过)",
                              "digest_ok": _gap_digest_ok,
                              "review_due": _gap.get("review_due") or _gap.get("review_at") or "(无)",
                              "reviewed_at": _gap.get("reviewed_at") or "",
                              "review_outstanding": not _gap.get("reviewed_at"),
                              "note": _gap.get("note", "")},
        },
        # 三值：NO_PAIRS ⇒ **null（没测到）**，不是 False（不是红）。
        "green": (None if cov["verdict"] == "NO_PAIRS"
                  else ((not fail) and not global_warnings
                        and cov["judged"] > 0 and cov["verdict"] == "COVERED")),
        "coverage_rate": cov["rate"],
        "coverage_verdict": cov["verdict"],
        "note": "并发=告警不改 rc；丢失更新（字段变了无留痕）=失败；"
                "judged=0 ⇒ 判据未被数据覆盖（不是绿，是没测到）；"
                "**行/卡/时刻在顶层，豁免口径（三格/closure/offset）在 exempt**",
    }, ensure_ascii=False, indent=1))
    # rc：真丢了更新 ⇒ 20（红）；没丢但覆盖率不足 ⇒ 21（判据未生效，不等于绿）。
    # 陈方瑟："跳过太多"与"没问题"在 green 字段上同形 ⇒ 必须给不同的码。
    # rc 语义（一个码只表示一件事；同时成立时取最重，但**全部列出**，不让读者以为只有一种）：
    #   20 = 这张卡/这些卡**真的丢了更新**
    #   21 = 有可比对的对子，但判得太少（覆盖率 <0.5）⇒ 判据未生效
    #   22 = **没有可判对象**（pairs=0）⇒ 没测到，不是绿
    #   23 = 全台账级告警（界后缺 by_session 且不在白名单）——**不属于本卡**
    _codes = []
    if not _bt:
        _codes.append(2)
    if fail:
        _codes.append(20)
    # ★ 全局告警**只在整表模式**（--all）改 rc：单卡查询时它是"别人的事"，
    #   跟着每张卡一起红就退回她批的那种噪声（"每张卡都会红 ⇒ 红失去信号价值"）。
    if global_warnings and not a.task:
        _codes.append(23)
    elif global_warnings:
        print("[merge-check] ℹ 全台账级告警 %d 条（不属于本卡，不影响本卡 rc；整表跑 --all 才计入 23）"
              % len(global_warnings), file=sys.stderr)
    if cov["verdict"] == "E_UNVERIFIED":
        _codes.append(21)
    if cov["verdict"] == "NO_PAIRS":
        _codes.append(22)
    # ★★ 陈方瑟 2026-11-28 14:2x：这条原先只落 stderr 明示，**rc 不变** ⇒
    #   只读 rc 的调用方仍然分辨不出"跑了没找到"与"没跑"。
    #   更靠前一层：boundary 解析失败时全部行按历史豁免 ⇒ 这不是"判不了"，是"**判为无罪**"（fail-open）。
    #   她的判词：豁免把"不能判"变成"判为无罪"，与今晚修的所有 fail-open 同族。
    #   ⇒ 按《判据件契约_V1》落 rc=2（判据失效），并让 2 取最重（min 语义下 2 < 20/21/22/23）。
    _why = {2: "判据失效(边界提交解析失败⇒全量按历史豁免，本次结论不可用)",
            20: "真丢更新", 21: "覆盖率不足(判据未生效)", 22: "没有可判对象(没测到≠绿)",
            23: "全台账级告警(非本卡)"}
    if _codes:
        # ★ 分母必须与码同屏（陈方瑟 2026-11-28 14:2x）：rc 对了但读者不知道判了多少对，
        #   等于把"判了 38 对"与"判了 0 对"报成同一句。
        # ★★ 陈方瑟 2026-11-29T01:29：**零计数要打印**。
        #   把 23 从断言里删掉之后，"这个码还存在"就只有读代码的人知道；
        #   而 0.64% 覆盖率那份报表已经证明：没人读代码的时候，报表里没有的数等于不存在。
        # ★★ 陈方瑟 2026-11-29T05:02：**rc 取 min 时，被掩盖的类别只读 rc 的人看不见**。
        #   「rc 可以被最严重的那一类占用，但被它掩盖的类别必须在同一行同屏。」
        #   此刻 rc=20（真丢更新），而 ts_missing_unjudgeable 31 行（23 类）、覆盖率 0.83%（21 类）都不在 rc 上，
        #   两者处置人不同 ⇒ 同屏把数印出来，别让只读 rc 的验收脚本以为"只有一件事"。
        _sup = []
        if ts_missing_unjudgeable and 23 in _codes:
            _sup.append("23: ts_missing_unjudgeable=%d" % len(ts_missing_unjudgeable))
        if _off_bad:
            _sup.append("23: ts_offset_unsupported=%d" % len(_off_bad))
        if not sid_closure["holds"]:
            _sup.append("23: E_SID_CLOSURE_BROKEN delta=%d" % (_miss2 - _sum3))
        _gw_other = [w for w in global_warnings
                     if w.get("kind") not in ("ts_missing_unjudgeable", "ts_offset_unsupported",
                                              "sid_closure_broken")]
        if _gw_other:
            _sup.append("23: global_warnings_other=%d" % len(_gw_other))
        if 21 in _codes:
            _sup.append("21: coverage=%s" % cov.get("rate"))
        _all = sorted({20, 21, 22, 23} | set(_codes))
        print("[merge-check] rc 汇总：" + " + ".join("%d(%s%s)" % (c, _why.get(c, "?"),
              "" if c in _codes else "=0次") for c in _all)
              + " ⇒ 取 %d%s ｜分母 pairs=%d judged=%d skipped=%d verdict=%s"
              % (min(_codes),
                 ("（另有 " + "；".join(_sup) + "）") if _sup else "（无被掩盖类别）",
                 cov["pairs"], cov["judged"], cov["skipped"], cov["verdict"]),
              file=sys.stderr)
    return min(_codes) if _codes else 0


if __name__ == "__main__":
    sys.exit(main())
