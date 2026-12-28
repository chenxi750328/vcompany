#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ft-bidirectional-table.py — 从三份 TR1 OR 清单**机器生成**双向表（OR→FT / FT→OR）

为什么必须机器生成（CTO 2026-11-30T05:33）：
  手抄的双向表 = 今晚所有过期坐标的来源：写的时候对，件一长就废，
  而且旁人无法判断它是"生成时的真值"还是"抄的时候看串了行"。
  ⇒ 表必须由脚本打印，并附生成命令 + 当次输出。

口径（与 ors json 的 `_ft_format` 一致）：
  `ft` 是字符串列表，每个元素 = "<FT id> <一句验收摘要>"，**id = 首个空格前的 token**。

用法：
  python3 tools/ft-bidirectional-table.py            # 纯文本两表
  python3 tools/ft-bidirectional-table.py --markdown  # markdown 两表（直接贴进件）
  python3 tools/ft-bidirectional-table.py --selfcheck # 自证：夹具上两表互为逆映射

退出码：0 正常；2 数据缺失（无 ors*.json / 无 ft）；3 发现不一致（重复认领 / 空挂）。
"""

import glob
import json
import os
import subprocess
import sys

DEFAULT_DIR = "docs/ipd/TR1"


SHARED = {}   # ft_id -> set(or_id)：由件的顶层 `_ft_shared_with` 显式声明"共享"（canonical，CTO c-228）
SHARED_WHY = {}
SHAPES = {}  # 件名 -> (_ft_format 形状, 共享键载体)
DEPRECATED = set()  # ft_id -> 声明理由（`_ft_shared_why`；CTO 要求"说清为什么共用"）


def load(dirpath, files=None):
    rows = []  # (or_id, ft_id, summary, source_file)
    paths = ([os.path.join(dirpath, f) for f in files] if files
             else sorted(glob.glob(os.path.join(dirpath, "ors*.json"))))
    for path in paths:
        try:
            data = json.load(open(path, encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        _fmt = data.get("_ft_format")
        _shape = "dict" if isinstance(_fmt, dict) else ("str" if isinstance(_fmt, str) else "absent")
        _carrier = "canonical" if data.get("_ft_shared_with") is not None else (
            # ★ 2026-11-30T21:3x 同侪（架构席）按代码算谓词后指出：`-` 会被读成"不适用/读不到/未定"，
            #   而它实际的含义是**两个共享键都没有（无载体）**。符号必须说出自己的谓词。
            "legacy" if data.get("_shared_ft") is not None else "none_of_two")
        SHAPES[os.path.basename(path)] = (_shape, _carrier)
        for ft_id, owners in (data.get("_ft_shared_with") or {}).items():
            if str(ft_id).startswith("_"):
                # 兼容 CTO 早期形态：`_ft_shared_with: {FT: [...], "_why": "…"}`（理由内嵌）
                if ft_id == "_why" and isinstance(owners, str):
                    SHARED_WHY["*"] = owners
                continue
            SHARED.setdefault(ft_id, set()).update(owners if isinstance(owners, list) else [owners])
        _why_raw = data.get("_ft_shared_why") or {}
        if isinstance(_why_raw, str):      # 允许整件一句话的理由
            SHARED_WHY["*"] = _why_raw
        elif isinstance(_why_raw, dict):
            for ft_id, why in _why_raw.items():
                SHARED_WHY[ft_id] = why
        # legacy 键（CTO 07:5x 造的 `_shared_ft`）仍读，但必须印 DEPRECATED，不许静默接受
        for ft_id, owners in (data.get("_shared_ft") or {}).items():
            if str(ft_id).startswith("_"):
                if ft_id == "_why" and isinstance(owners, str):
                    SHARED_WHY["*"] = owners          # 内嵌理由，不是 FT id
                continue
            SHARED.setdefault(ft_id, set()).update(owners if isinstance(owners, list) else [owners])
            DEPRECATED.add(f"_shared_ft:{ft_id}")
        for o in data.get("ors", []) or []:
            oid = str(o.get("orId") or "").strip()
            if not oid:
                continue
            for item in o.get("ft") or []:
                s = str(item).strip()
                if not s or s in ("—", "-", "n/a"):
                    continue
                parts = s.split(None, 1)
                ft = parts[0]
                if not ft.startswith("FT-"):
                    continue          # "待 TR2 分解" 之类尚未落地
                rows.append((oid, ft, parts[1] if len(parts) > 1 else "", os.path.basename(path)))
    return rows


def or_internal_dups(rows):
    """同一 OR 的 ft 里同一 FT 写两遍（CTO 叫 FT_DUP_IN_OR）——与"跨 OR 双认领"修法不同：
    一个改归属，一个删重复元素。"""
    seen = {}
    bad = []
    for oid, ft, _s, _f in rows:
        key = (oid, ft)
        if key in seen:
            bad.append(f"E_FT_DUP_IN_OR:{oid} 的 ft 里 {ft} 出现两次")
        seen[key] = True
    return bad


def problems(rows):
    bad = []
    by_ft = {}
    for oid, ft, _s, _f in rows:
        by_ft.setdefault(ft, set()).add(oid)
    # ★ 双向核对（陈方思 2026-11-30T08:5x 报洞）：判据原来只查"实际 ⊆ 声明"，
    # 不查"声明 ⊆ 实际" ⇒ 声明可以腐烂而全绿（多列一个不认领的 OR、或 FT 改名后声明成孤儿）。
    # 判据：**声明里的每个 (ft, or) 对必须确实成立**，否则声明不是"事实的声明"而是"免红通行证"。
    for ft, declared in sorted(SHARED.items()):
        actual = by_ft.get(ft, set())
        if not actual:
            bad.append(f"E_FT_SHARED_STALE_DECLARED:{ft} 声明了共享，但没有任何 OR 认领这个 FT（孤儿声明）")
            continue
        extra = set(declared) - actual
        if extra:
            bad.append(f"E_FT_SHARED_STALE_DECLARED:{ft} 声明里多列了不认领它的 {sorted(extra)}"
                       f"（实际认领者={sorted(actual)}）")
        if len(actual) > 1 and set(declared) - extra != actual:
            missing = actual - set(declared)
            if missing:
                bad.append(f"E_FT_SHARED_STALE_DECLARED:{ft} 声明漏了实际认领者 {sorted(missing)}")
    # ★ 陈方思 2026-11-30T12:2x：**交集为空时 |A|=|B|=0 也是"对上了"（∅=∅ 恒真）**。
    #   ⇒ 只报"A 与 B 一致"没用，必须三值 + 逐件点名：|声明键组|、|实际认领组|、|交集|。
    _decl = {ft for ft, ors in SHARED.items() if len(ors) > 1 or by_ft.get(ft)}
    _act = {ft for ft, ors in by_ft.items() if len(ors) > 1}
    _inter = _decl & _act
    print(f"共享键三值｜声明键组={len(_decl)}｜实际多认领组={len(_act)}｜交集={len(_inter)}"
          f"｜逐件={sorted(_inter) or '（空：∅=∅ 不算确认）'}"
          f"｜只声明={sorted(_decl - _act) or '[]'}｜只认领={sorted(_act - _decl) or '[]'}", file=REPORT)
    for _d in sorted(DEPRECATED):
        print(f"DEPRECATED_FIELD:{_d}（仍在读，但 canonical = _ft_shared_with + _ft_shared_why；"
              f"证据：CTO c-228 键收敛）", file=sys.stderr)
    for ft, owners in sorted(by_ft.items()):
        if len(owners) > 1:
            declared = SHARED.get(ft, set())
            if declared == owners:
                _why = SHARED_WHY.get(ft, "") or SHARED_WHY.get("*", "")
                print(f"FT_SHARED_DECLARED:{ft} 被 {sorted(owners)} 共享"
                      f"｜理由={_why or '⚠ 未写 _ft_shared_why'}", file=sys.stderr)
                continue          # 已显式声明共享（顶层 _ft_shared_with）⇒ 不是错
            bad.append(f"E_FT_MULTI_CLAIM:{ft} 被 {sorted(owners)} 同时认领"
                       f"（已声明共享={sorted(declared) or '无'}；未声明共享即判红）")
    if not rows:
        bad.append("E_NO_FT:三份清单里没有任何已落地的 FT 编号")
    bad.extend(or_internal_dups(rows))
    return bad


REPORT = sys.stdout      # 落在 stdout；--markdown 时临时改 stderr


def render(rows, markdown):
    or_ids = []
    by_or = {}
    for oid, ft, summary, src in rows:
        if oid not in by_or:
            or_ids.append(oid)
            by_or[oid] = []
        by_or[oid].append((ft, summary, src))
    by_ft = {}
    for oid, ft, summary, src in rows:
        by_ft.setdefault(ft, []).append((oid, summary, src))

    out = []
    if markdown:
        out.append(f"**表 A · OR → FT**（{len(or_ids)} 条 OR / {len(by_ft)} 个 FT，机器生成）\n")
        out.append("| OR | FT | 验收摘要 |")
        out.append("|---|---|---|")
        for oid in or_ids:
            for ft, summary, _src in by_or[oid]:
                out.append(f"| {oid} | `{ft}` | {summary} |")
        out.append("")
        out.append(f"**表 B · FT → OR**（同一批数据反查，{len(by_ft)} 行）\n")
        out.append("| FT | 认领它的 OR | 验收摘要 |")
        out.append("|---|---|---|")
        for ft in sorted(by_ft):
            owners = by_ft[ft]
            out.append(f"| `{ft}` | {'、'.join(o for o, _s, _src in owners)} | {owners[0][1]} |")
    else:
        out.append(f"表 A · OR → FT｜OR={len(or_ids)}｜FT={len(by_ft)}")
        for oid in or_ids:
            for ft, summary, _src in by_or[oid]:
                out.append(f"  {oid} → {ft}  {summary}")
        out.append(f"表 B · FT → OR｜共 {len(by_ft)} 行")
        for ft in sorted(by_ft):
            s = "、".join(o for o, _s, _src in owners) if False else "、".join(
                o for o, _s, _src in by_ft[ft])
            out.append(f"  {ft} ← {s}")
    return "\n".join(out)


def selfcheck():
    import tempfile
    tmp = tempfile.mkdtemp(prefix="bidir-")
    data = {"ors": [
        {"orId": "OR-A", "ft": ["FT-X-001 甲", "FT-X-002 乙"]},
        {"orId": "OR-B", "ft": ["FT-Y-001 丙"]},
    ]}
    json.dump(data, open(os.path.join(tmp, "ors-a.json"), "w", encoding="utf-8"), ensure_ascii=False)
    rows = load(tmp)
    ok = True
    a = len(rows)
    b = len({ft for _o, ft, _s, _f in rows})
    print(f"  夹具：ft 行={a}｜唯一 FT={b}｜问题={len(problems(rows))}")
    ok = ok and a == 3 and b == 3 and not problems(rows)
    print(f"  {'✅' if ok else '❌'} 正常夹具：3 行 / 3 唯一 / 0 问题")

    dup = {"ors": [{"orId": "OR-A", "ft": ["FT-Z-001 甲"]},
                   {"orId": "OR-B", "ft": ["FT-Z-001 甲"]}]}
    json.dump(dup, open(os.path.join(tmp, "ors-b.json"), "w", encoding="utf-8"), ensure_ascii=False)
    os.unlink(os.path.join(tmp, "ors-a.json"))
    p = problems(load(tmp))
    ok = ok and len(p) == 1 and p[0].startswith("E_FT_MULTI_CLAIM")
    print(f"  {'✅' if ok else '❌'} 负控：同一 FT 被两条 OR 认领 ⇒ 报 1 条（实报 {len(p)}）")

    os.unlink(os.path.join(tmp, "ors-b.json"))

    # 负控③：孤儿声明（声明了根本不存在的 FT）——陈方思 08:5x 报的洞
    _sh = dict(SHARED); _why = dict(SHARED_WHY)
    SHARED.clear(); SHARED_WHY.clear()
    SHARED["FT-GONE-777"] = {"OR-A", "OR-B"}
    SHARED_WHY["FT-GONE-777"] = "历史遗留"
    orphan = {"ors": [{"orId": "OR-A", "ft": ["FT-Z-000 独占"]}]}
    json.dump(orphan, open(os.path.join(tmp, "ors-d.json"), "w", encoding="utf-8"), ensure_ascii=False)
    p4 = problems(load(tmp))
    good4 = len(p4) == 1 and p4[0].startswith("E_FT_SHARED_STALE_DECLARED")
    ok = ok and good4
    print(f"  {'✅' if good4 else '❌'} 负控③：孤儿声明（声明 FT-GONE-777 无人认领）⇒ 报 1 条 STALE（实报 {len(p4)}）")
    os.unlink(os.path.join(tmp, "ors-d.json"))
    # 负控④：声明里多列一个不认领它的 OR
    SHARED.clear(); SHARED_WHY.clear()
    SHARED["FT-X-901"] = {"OR-A", "OR-B", "OR-DOES-NOT-EXIST"}
    extra = {"ors": [{"orId": "OR-A", "ft": ["FT-X-901 s"]}, {"orId": "OR-B", "ft": ["FT-X-901 s"]}]}
    json.dump(extra, open(os.path.join(tmp, "ors-e.json"), "w", encoding="utf-8"), ensure_ascii=False)
    p5 = problems(load(tmp))
    good5 = any(x.startswith("E_FT_SHARED_STALE_DECLARED") and "OR-DOES-NOT-EXIST" in x for x in p5)
    ok = ok and good5
    print(f"  {'✅' if good5 else '❌'} 负控④：声明多列不认领者 ⇒ 报 STALE 并点名（实报 {len(p5)}）")
    os.unlink(os.path.join(tmp, "ors-e.json"))
    SHARED.clear(); SHARED.update(_sh); SHARED_WHY.clear(); SHARED_WHY.update(_why)

    dupin = {"ors": [{"orId": "OR-A", "ft": ["FT-Q-001 甲", "FT-Q-001 甲"]}]}
    json.dump(dupin, open(os.path.join(tmp, "ors-c.json"), "w", encoding="utf-8"), ensure_ascii=False)
    p3 = problems(load(tmp))
    ok = ok and len(p3) == 1 and p3[0].startswith("E_FT_DUP_IN_OR")
    print(f"  {'✅' if ok else '❌'} 负控②：同一 OR 同一 FT 写两遍 ⇒ 报 1 条 FT_DUP_IN_OR（实报 {len(p3)}）")
    os.unlink(os.path.join(tmp, "ors-c.json"))
    # ★ 两档 severity 的自证（CTO c-239）：**必须用夹具**，因为现盘语料已无 legacy 键，
    #   在真语料上跑两档都是 rc=0 —— 那证明的是"没有坏项"，不是"开关接上了"。
    _fx = os.path.join(tmp, "docs/ipd/TR1")
    os.makedirs(_fx, exist_ok=True)
    json.dump({"ors": [{"orId": "OR-L-001", "ft": ["FT-L-001 甲"]},
                       {"orId": "OR-L-002", "ft": ["FT-L-001 甲"]}],
               "_shared_ft": {"FT-L-001": ["OR-L-001", "OR-L-002"]}},
              open(os.path.join(_fx, "ors-legacy.json"), "w", encoding="utf-8"), ensure_ascii=False)
    r_def = subprocess.run([sys.executable, os.path.abspath(__file__), "--dir", _fx],
                           capture_output=True, text=True)
    r_str = subprocess.run([sys.executable, os.path.abspath(__file__), "--dir", _fx, "--strict-legacy"],
                           capture_output=True, text=True)
    g1 = r_def.returncode == 0 and "DEPRECATED_FIELD" in (r_def.stdout + r_def.stderr)
    g2 = r_str.returncode == 3
    ok = ok and g1 and g2
    print(f"  {'✅' if g1 else '❌'} 两档①默认档（夹具含 legacy 键）⇒ rc=0 且照印计数（rc={r_def.returncode}）")
    print(f"  {'✅' if g2 else '❌'} 两档②门禁档 --strict-legacy ⇒ 同一夹具 rc=3（rc={r_str.returncode}）")

    # ★ 负控⑨：**拼错的门禁开关必须被判为用法错，不许静默退化成报告档**
    _r = subprocess.run([sys.executable, os.path.abspath(__file__), "--strict-legcy"],
                        capture_output=True, text=True)
    g9 = _r.returncode == 64 and "UNKNOWN_FLAG" in (_r.stdout + _r.stderr)
    ok = ok and g9
    print(f"  {'✅' if g9 else '❌'} 负控⑨：`--strict-legcy`（拼错）⇒ rc=64 且点名 UNKNOWN_FLAG"
          f"（实 rc={_r.returncode}）—— 否则门禁档静默退化成报告档 rc=0")

    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 1



# ─────────────────────────── 灰区机检（--grey-band） ───────────────────────────
GREY_PRED = ("对 = 台账里**同时**有 `description` 与 `description_text` 两字段且都非空的行；"
             "J = 两值字符 3-gram 集合的 Jaccard；按 `id` 去重取最新行")


def _grams(t: str) -> set:
    t = "".join((t or "").split())
    return {t[i:i + 3] for i in range(len(t) - 2)} if len(t) >= 3 else ({t} if t else set())


def _jaccard(a: str, b: str) -> float:
    A, B = _grams(a), _grams(b)
    if not A or not B:
        return 0.0
    return len(A & B) / len(A | B)


def grey_selftest(lo=0.3, hi=0.5):
    """灰区判据三阶自证：正控（带内必须数到）｜负控（1.0 / 0.0 不许进）｜边界（恰=hi 属带外）。"""
    def band(j):
        return lo <= j < hi
    # 正控：A={1..10} B={5..14} ⇒ ∩=6 ∪=14 ⇒ 0.4286 ∈ 带内
    ja = _jaccard("abcde fghij", "efghi jklmn")
    # 负控①：完全相同 ⇒ 1.0，不许进带
    jb = _jaccard("同一个值同一个值", "同一个值同一个值")
    # 负控②：完全不同 ⇒ 0.0，不许进带
    jc = _jaccard("甲乙丙丁戊", "子丑寅卯辰")
    ok = band(ja) and not band(jb) and not band(jc)
    print(f"  {'✅' if band(ja) else '❌'} 正控：J={ja:.4f} ⇒ 必须在灰区[{lo},{hi}) 里")
    print(f"  {'✅' if not band(jb) else '❌'} 负控①：J={jb:.4f}（相同）⇒ **不许**进灰区")
    print(f"  {'✅' if not band(jc) else '❌'} 负控②：J={jc:.4f}（无关）⇒ **不许**进灰区")
    # 边界：恰 hi 必须落在带外（右开区间）
    edge = band(hi)
    ok &= not edge
    print(f"  {'✅' if not edge else '❌'} 边界：J 恰={hi} ⇒ 右开，**不许**算命中")
    print(f"\n灰区自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3


def grey_band(lo: float, hi: float, path="data/task-registry.jsonl"):
    """灰区＝J∈[lo,hi) 的对数。**0 必须印出来**（省了等于这维不存在）。"""
    import json as _json
    cards = {}
    try:
        for line in open(path, encoding="utf-8", errors="ignore"):
            line = line.strip()
            if not line:
                continue
            try:
                r = _json.loads(line)
            except _json.JSONDecodeError:
                continue
            k = r.get("id") or r.get("task_id")
            if k:
                cards[k] = r
    except OSError as e:
        print(f"UNJUDGEABLE:NO_LEDGER {path}（{e}）⇒ 一节都没算", file=sys.stderr)
        return 2
    pairs, js = 0, []
    for k, r in cards.items():
        a = (r.get("description") or "").strip()
        b = (r.get("description_text") or "").strip()
        if not a or not b:
            continue
        pairs += 1
        js.append((k, _jaccard(a, b)))
    BANDS = [(0.0, 0.1), (0.1, 0.3), (lo, hi), (hi, 0.7), (0.7, 1.0)]
    hist = {f"[{x:.1f},{y:.1f})": 0 for x, y in BANDS}
    hist["=1.0"] = 0
    for _, j in js:
        if abs(j - 1.0) < 1e-12:
            hist["=1.0"] += 1
            continue
        for x, y in BANDS:
            if x <= j < y:
                hist[f"[{x:.1f},{y:.1f})"] += 1
                break
    grey = sum(1 for _, j in js if lo <= j < hi)
    print(f"[谓词] {GREY_PRED}")
    print(f"[分母] 台账卡={len(cards)}｜**两字段都非空的对={pairs}**｜单位=卡（不是行）")
    print(f"[灰区] J∈[{lo},{hi}) 的对 = **{grey} / {pairs}**"
          f"（{'空区' if grey == 0 else '有命中'}；**0 也印，省了等于这维不存在**）")
    print("[分布] " + "｜".join(f"{k}={v}" for k, v in hist.items()))
    for k, j in sorted(js, key=lambda x: x[1])[:5]:
        print(f"  最低 J={j:.4f} {k}")
    return 0



def main(argv):
    # ★ 2026-11-30T14:4x 陈方思：观测量原来打在 stderr ⇒ `… 2>/dev/null | grep 形状` 得 0，
    #   而「没读到」与「说 0/5」完全同形。规矩：**观测量走 stdout，人读告警走 stderr**。
    #   `--markdown` 例外（那时 stdout 只放可贴进件的表格），诊断改走 stderr 且**在首行说明**。
    # ★★ 2026-11-30T18:3x 自纠（arg-wiring 探针逼出来的）：本件是**手写 argv 解析**，
    #   未知开关会被**静默忽略** ⇒ `--strict-legcy`（拼错）照样 rc=0 跑报告档。
    #   那意味着**一个拼错的门禁开关，会静默退化成报告档**，而报告档的 rc 是 0。
    #   处置：未知 `--*` 一律 rc=64（EX_USAGE，caller 错），不许"忽略后照跑"。
    _KNOWN = {"--markdown", "--selfcheck", "--strict-legacy", "--dir", "--files",
              "--grey-band", "--grey-lo", "--grey-hi"}
    _TAKES_VAL = {"--dir", "--files", "--grey-lo", "--grey-hi"}
    _unknown = []
    _i = 0
    while _i < len(argv):
        _t = argv[_i]
        if _t.startswith("--") and _t not in _KNOWN:
            _unknown.append(_t)
        if _t in _TAKES_VAL:
            _i += 2
            continue
        _i += 1
    if _unknown:
        print(f"UNKNOWN_FLAG:{' '.join(_unknown)} ⇒ 未知开关不得静默忽略"
              f"（已知：{sorted(_KNOWN)}）。拼错的 --strict-legacy 若被忽略，门禁档会静默退化成报告档(rc=0)",
              file=sys.stderr)
        return 64
    global REPORT
    REPORT = sys.stderr if "--markdown" in argv else sys.stdout
    if "--markdown" in argv:
        print("[stderr] --markdown 模式：stdout 只有表格，观测/摘要在此流", file=sys.stderr)
    if "--selfcheck" in argv and "--grey-band" not in argv:
        return selfcheck()
    if "--grey-band" in argv:
        # ★ 2026-12-01T08:1x 陈方弦：「J∈[0.3,0.5) = 0 对」这条现在是**我报的灰区为空**，
        #   而空区最难被复核（「没有」与「我没扫到」在输出上同形）⇒ 加成机检一档后，
        #   它变成"跑出来的 0"，且**分母外显**（扫了多少对、灰区几对、命中几对）。
        #   形式照本件既有形态：同屏印 谓词原文 + 分母 + 零不省（§9.683）。
        lo = float(argv[argv.index("--grey-lo") + 1]) if "--grey-lo" in argv else 0.3
        hi = float(argv[argv.index("--grey-hi") + 1]) if "--grey-hi" in argv else 0.5
        if "--selfcheck" in argv:
            return grey_selftest(lo, hi)
        return grey_band(lo, hi)
    dirpath = DEFAULT_DIR
    if "--dir" in argv:
        dirpath = argv[argv.index("--dir") + 1]
    files = None
    if "--files" in argv:
        files = [f.strip() for f in argv[argv.index("--files") + 1].split(",") if f.strip()]
    rows = load(dirpath, files)
    if not rows:
        print(f"UNJUDGEABLE:DATA_MISSING {dirpath} 下没有任何已落地的 FT 编号", file=sys.stderr)
        return 2
    print(render(rows, markdown="--markdown" in argv))
    # ★ 两档 severity（CTO c-239 裁定，与 `tools/ors-ft-claim-check.py` 同形态）：
    #   默认 = **报告档**（印 DEPRECATED_FIELD 与计数，rc=0，不进 findings）；
    #   门禁 = `--strict-legacy`（同一批项判红 rc=3）。
    #   计数永不归零：不判红 ≠ 消失。判断红只有两种结局——语料永久红变背景噪声，或有人嫌吵把判据删掉。
    _strict_legacy = "--strict-legacy" in argv
    bad = problems(rows)
    # 形状是观测量（CTO c-231）："坏项 0"与"0 件靠兼容路径"是两个不同的好消息，不许印成同一行
    _c = {}
    for _sh in SHAPES.values():
        _c[_sh[0]] = _c.get(_sh[0], 0) + 1
    _n = len(SHAPES)
    # ★ 同侪：两维各自求和都=5 ⇒ **独立两维**；此前印在同一行末尾，`- 4/5` 会被读成第一维的第四格。
    #   ⇒ 分两行、各带自己的分母名；`legacy 0` 仍印（0 不能省，省了等于"这维不存在"）。
    print("形状(观测量)｜维度① _ft_format｜分母=" + str(_n) + " 件｜"
          + "｜".join(f"{k} {v}/{_n}" for k, v in sorted(_c.items())), file=REPORT)
    _t = {}
    for _sh in SHAPES.values():
        _t[_sh[1]] = _t.get(_sh[1], 0) + 1
    print("形状(观测量)｜维度② 共享键载体｜分母=" + str(_n) + " 件｜"
          + "｜".join(f"{k} {_t.get(k, 0)}/{_n}" for k in ("canonical", "legacy", "none_of_two"))
          + "｜谓词：canonical=`_ft_shared_with is not None`｜legacy=`_shared_ft is not None`"
            "｜none_of_two=两个都为 None（**无载体**，不是『不适用/未定』）", file=REPORT)
    print(f"\n[summary] OR={len({o for o, _f, _s, _x in rows})}｜FT={len({f for _o, f, _s, _x in rows})}"
          f"｜认领行={len(rows)}｜重复认领={len(bad)}", file=REPORT)
    for b in bad:
        print(b, file=REPORT)
    if _strict_legacy and DEPRECATED:
        for _d in sorted(DEPRECATED):
            print(f"E_DEPRECATED_FIELD:{_d}（门禁档 --strict-legacy；默认档只报不判红，计数永不归零）",
                  file=sys.stderr)
        return 3
    return 3 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
