#!/usr/bin/env python3
"""TSK-DEL-0698 判据件：task-update 落 verified_by_ag 等"只写值"字段时必须留 field_set 留痕。

★ 本件服务的是 RR-05（verified_by_ag ≠ 执行者）能**被反查**：
   我 2026-11-28T20:5x 实测量到的 69/69 = 已写的 69 张卡**全部无痕** ⇒ 判据读的是不可追溯的字段。
   判据依赖不可追溯的字段 ⇒ 判据自己也不可追溯。

三阶自证（R-20261211）：
  ① 显影剂：把生产件的留痕调用**变异掉**（复制件里删那一行）⇒ 值仍然会变、change_history 仍然没有
     field_set ⇒ 本件必须红。**这一步就是"改前"的现场复现**（AC①），不靠记忆也不靠 git 回溯。
  ② 生产件：走同一路径 ⇒ 必须绿，且 from/to/by/by_session/ts 六键齐全、from 是真旧值（AC②④）。
  ③ 双向：同值再写 ⇒ E_NO_OP_WRITE rc=21 且台账零新增（AC③）；A→B ⇒ 第二条 from==A（AC④）。

用法：
  python3 tools/fieldset-trace-0698.py --selftest   # 三阶自证，末行 ##FIELDSET_DONE pass=N fail=M
  python3 tools/fieldset-trace-0698.py --audit      # 台账全量：值变过但 change_history 无 field_set 的卡（AC⑤⑥）
退出码：0 全绿｜1 判据自身坏（有 fail）｜2 崩溃/无法断言
"""
import argparse, ast, json, os, re, shutil, subprocess, sys, tempfile
from datetime import datetime, timedelta, timezone

# ★ 陈方弦 2026-11-29T00:01 §三：引用断言数必须带 (件 blob, 时刻) —— 判据自己盖章。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp

TZ = timezone(timedelta(hours=8))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TU = os.path.join(ROOT, "tools", "task-update.py")
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")
KEYS = ("action", "field", "from", "to", "by", "by_session", "ts")


def seed(sb, extra=None):
    row = {"id": "TSK-DEL-9901", "title": "沙箱卡", "status": "open",
           "owner_seat": "chenzhengfei", "created_ts": "2026-11-28T21:00:00+08:00",
           "updated_ts": "2026-11-28T21:00:00+08:00", "acceptance_criteria": ["a"],
           "test_cases": [], "change_history": []}
    row.update(extra or {})
    path = os.path.join(sb, "reg.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return path


def rows(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


def run_tu(path, *args, tool=None):
    env = {**os.environ, "TASK_REGISTRY": path}
    return subprocess.run([sys.executable, tool or TU, *args], capture_output=True, text=True, env=env)


def last_field_sets(row, field=None):
    out = []
    for h in (row.get("change_history") or []):
        if h.get("action") == "field_set" and (field is None or h.get("field") == field):
            out.append(h)
    return out


def mutate_out_trace(sb, anchor):
    """① 显影剂：复制生产件，删掉"补留痕"的调用 ⇒ 基线（改前）状态。"""
    src = open(TU, encoding="utf-8").read()
    if anchor not in src:
        return None
    # ★ 替换串必须自带行尾换行：漏了会把下一行接上来 ⇒ IndentationError ⇒ "基线跑不起来"被我读成"基线没留痕"。
    #   实测踩过一次（21:42:43）。
    mutated = src.replace(anchor, "    _n_fs = 0  # 变异：不补留痕（基线）\n", 1)
    try:
        ast.parse(mutated)          # 候选先过语法：变异体坏了要当场知道，不能跑出一个"看起来红"的结果
    except SyntaxError:
        return None
    path = os.path.join(ROOT, "tools", ".fs0698_mut.py")
    open(path, "w", encoding="utf-8").write(mutated)
    return path


def ast_value_only_fields():
    """AC⑥ 机械清单：new_row 写入的字段 减去 已被别的 action 记过的字段。"""
    src = open(TU, encoding="utf-8").read()
    tree = ast.parse(src)
    written = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store):
            v = n.value
            if isinstance(v, ast.Name) and v.id == "new_row" and isinstance(n.slice, ast.Constant) \
                    and isinstance(n.slice.value, str):
                written.add(n.slice.value)
    traced_elsewhere = {"status", "note", "owner_seat", "acceptance_criteria", "title", "test_cases",
                        "test_cases_ts", "spec_gap", "deliverables", "ac_versions",
                        "change_history", "by", "ev", "updated_ts", "reason_note"}
    internal = {k for k in written if k.startswith("_")}
    return sorted(written - traced_externally_placeholder(traced_elsewhere) - internal)


def traced_externally_placeholder(s):
    return set(s)


def declared_fields():
    src = open(TU, encoding="utf-8").read()
    m = re.search(r"FIELD_SET_TRACED = \((.*?)\)", src, re.S)
    if not m:
        return []
    return sorted(re.findall(r'"([a-z_]+)"', m.group(1)))


def selftest():
    ok = fail = 0
    msgs = []

    def chk(name, cond, detail=""):
        nonlocal ok, fail
        if cond:
            ok += 1
            msgs.append("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            fail += 1
            msgs.append("❌ %s%s" % (name, ("｜" + detail) if detail else ""))

    sb = tempfile.mkdtemp(prefix="fs0698-")
    try:
        # ① 显影剂（改前）：变异掉留痕调用 ⇒ 值变、无 field_set ⇒ 本件必须判红
        anchor = "    _n_fs = append_field_sets(current, new_row)\n"
        mut = mutate_out_trace(sb, anchor)
        p = seed(sb)
        if mut:
            r = run_tu(p, "--id", "TSK-DEL-9901", "--verified-by", "陈方弦", tool=mut)
            os.remove(mut)
            last = rows(p)[-1]
            base_red = (last.get("verified_by_ag") == "陈方弦") and not last_field_sets(last, "verified_by_ag")
            chk("① 显影剂（改前状态复现）：值变了但 change_history 无 field_set ⇒ 判红",
                base_red, "after=%r sets=%d" % (last.get("verified_by_ag"), len(last_field_sets(last))))
        else:
            chk("① 显影剂：锚点未命中（生产件已变）⇒ 无法复现改前状态", False, "anchor 未找到")

        # ② 生产件（改后）：绿 + 六键齐全 + from 为真旧值
        p = seed(sb)
        r1 = run_tu(p, "--id", "TSK-DEL-9901", "--verified-by", "陈方弦")
        last = rows(p)[-1]
        sets = last_field_sets(last, "verified_by_ag")
        chk("② 生产件：--verified-by 后新增 action=field_set", len(sets) == 1, "sets=%d" % len(sets))
        if sets:
            miss = [k for k in KEYS if k not in sets[-1]]
            chk("② 六键齐全（action/field/from/to/by/by_session/ts）", not miss, "缺=%r" % miss)
            chk("② to 与字段实际值一致", sets[-1].get("to") == last.get("verified_by_ag"),
                "to=%r vby=%r" % (sets[-1].get("to"), last.get("verified_by_ag")))
            chk("④ 首写 from 为 null 且键存在（不是缺键）", "from" in sets[-1] and sets[-1].get("from") is None)

        # ④ A→B：第二条 from 必须等于 A（读的真旧值，不是抄的）
        r2 = run_tu(p, "--id", "TSK-DEL-9901", "--verified-by", "陈正齐")
        sets = last_field_sets(rows(p)[-1], "verified_by_ag")
        chk("④ 第二次写入的 from == 第一次的 to（真旧值）",
            len(sets) == 2 and sets[-1].get("from") == "陈方弦" and sets[-1].get("to") == "陈正齐",
            "from=%r to=%r" % (sets[-1].get("from") if sets else None, sets[-1].get("to") if sets else None))

        # ③ 同值再写：rc=21 且台账零新增（不许伪造 from!=to 的假行）
        before = len(rows(p))
        r3 = run_tu(p, "--id", "TSK-DEL-9901", "--verified-by", "陈正齐")
        after = len(rows(p))
        chk("③ 同值再写：E_NO_OP_WRITE rc=21 且台账零新增",
            r3.returncode == 21 and ("E_NO_OP_WRITE" in (r3.stdout + r3.stderr)) and after == before,
            "rc=%d rows %d→%d" % (r3.returncode, before, after))

        # ⑨ 清空通道（RR-05 自签处置）：`--clear-verified-by` 必须是一等动作且留痕 from→**null**
        #    ★ 口径变更 2026-11-29T20:50（陈方弦 chat-…162828 §二 实核）：
        #      原来落空串 `""`，它对两种读法给相反结论 ——
        #        `if r.get("verified_by_ag"):`            ⇒ 假 ⇒ 未核验 ✔
        #        `if r.get("verified_by_ag") is not None:` ⇒ 真 ⇒ **已核验** ✗
        #      三态（从未写=None / 写过又撤=已撤 / 核过=ag_id）被压成两个可读值。
        #      ⇒ 值域定为 `null | canonical ag_id`；"撤回过"是 history.unverify 的事实，不是字段的值。
        #    ★ 回归清单（改口径时把断言里的旧值列出来，arch §9.368 ⑤）：本文件 ⑨ 是唯一一处写死 `""` 的断言。
        p2 = seed(sb, {"id": "TSK-DEL-9902", "verified_by_ag": "chenzhengqi", "owner_seat": "chenzhengqi"})
        r_noreason = run_tu(p2, "--id", "TSK-DEL-9902", "--clear-verified-by")
        chk("⑨ 清空必须带 --reason（否则 rc=26 且台账零新增）",
            r_noreason.returncode == 26 and len(rows(p2)) == 1,
            "rc=%d rows=%d" % (r_noreason.returncode, len(rows(p2))))
        r_clear = run_tu(p2, "--id", "TSK-DEL-9902", "--clear-verified-by",
                         "--reason", "RR-05 字面自签，按 VP 裁定 2 清空")
        lastc = rows(p2)[-1]
        setsc = last_field_sets(lastc, "verified_by_ag")
        chk("⑨ 清空后留痕 from=旧值 / to=null（不是'我什么都没做'，也不是空串）",
            bool(setsc) and setsc[-1].get("from") == "chenzhengqi" and setsc[-1].get("to") is None,
            "from=%r to=%r" % (setsc[-1].get("from") if setsc else None,
                               setsc[-1].get("to") if setsc else None))

        # ⑩ 撤销核验必须有自己的 action（VP 2026-11-29T00:00 §三：撤销不是 field_set 的特殊情形）
        p3 = seed(sb, {"id": "TSK-DEL-9905", "verified_by_ag": "chenzhengqi", "owner_seat": "chenzhengqi"})
        run_tu(p3, "--id", "TSK-DEL-9905", "--clear-verified-by", "--reason", "RR-05 字面自签")
        lastu = rows(p3)[-1]
        acts = [h.get("action") for h in (lastu.get("change_history") or [])]
        uv = [h for h in (lastu.get("change_history") or []) if h.get("action") == "unverify"]
        chk("⑩ 清空留下 action=unverify（不只 field_set）", bool(uv), "actions=%s" % acts)
        chk("⑩ unverify 自带 from/to/reason（读者能看出这是撤销，不是字段被误清）",
            bool(uv) and uv[-1].get("from") == "chenzhengqi" and uv[-1].get("to") == ""
            and bool(str(uv[-1].get("reason") or "").strip()),
            "from=%r to=%r reason=%r" % (uv[-1].get("from") if uv else None,
                                         uv[-1].get("to") if uv else None,
                                         (uv[-1].get("reason") or "")[:24] if uv else None))
        # ⑪ 无变化的 `--verified-by ""` 必须被 no-op 门挡（章 by/ev 不算"被改的内容"）
        p4 = seed(sb, {"id": "TSK-DEL-9906", "verified_by_ag": "chenzhengqi", "owner_seat": "chenzhengqi"})
        before = len(rows(p4))
        r_noop = run_tu(p4, "--id", "TSK-DEL-9906", "--verified-by", "")
        chk("⑪ `--verified-by ""` 撞 no-op 门（rc=21、零新增；by/ev 是章不是内容）",
            r_noop.returncode == 21 and len(rows(p4)) == before,
            "rc=%d rows %d→%d" % (r_noop.returncode, before, len(rows(p4))))

        # ⑥ 清单：声明的字段集合 == AST 机械复算的"只写值"集合
        dec, mech = declared_fields(), ast_value_only_fields()
        chk("⑥ 留痕字段清单可由 AST 机械复算（声明 == 复算）", dec == mech,
            "声明-%d 复算-%d 差=%r" % (len(dec), len(mech), sorted(set(dec) ^ set(mech))[:6]))
        chk("⑥ verified_by_ag 在清单内", "verified_by_ag" in dec)

        # ⑤ 可反查：给出反查命令并实跑（在沙箱上）
        # ★ 自捕（2026-11-29T00:22）：本段原来复用上面的 `p`，而 `seed()` 每次返回**同一个文件名**
        #   ⇒ 谁最后 seed，⑤ 就查谁。我插了 ⑪（`--verified-by ""` 撞 no-op、零新增）之后，
        #   最后一个 seed 变成"没有 field_set 的那张卡" ⇒ ⑤ 无端变红。
        #   **判据的命运不该取决于它是第几个跑的** —— ⑤ 自己造现场、自己验。
        p5 = seed(sb, {"id": "TSK-DEL-9907", "owner_seat": "chenzhengqi"})
        run_tu(p5, "--id", "TSK-DEL-9907", "--verified-by", "陈方弦")
        q = ("python3 -c \"import json;rows=[json.loads(l) for l in open('%s',encoding='utf-8') if l.strip()];"
             "print([{k:h.get(k) for k in ('field','from','to','by','by_session','ts')} "
             "for r in rows for h in (r.get('change_history') or []) if h.get('action')=='field_set'])\"" % p5)
        rr = subprocess.run(["bash", "-c", q], capture_output=True, text=True)
        chk("⑤ 反查命令可复现（打印 field/from/to/by/by_session/ts）",
            rr.returncode == 0 and "field_set" not in rr.stdout and "'field'" in rr.stdout, rr.stdout.strip()[:80])
    finally:
        shutil.rmtree(sb, ignore_errors=True)

    print("\n".join(msgs))
    # ⑳ 撤销覆盖三数必须自洽（A/B/C）—— 陈小九-VP 0643/0647 那一对暴露的：有文字无动作
    import io as _io
    import contextlib as _ctx
    _buf = _io.StringIO()
    with _ctx.redirect_stdout(_buf):
        audit()
    _a = json.loads(_buf.getvalue().strip().splitlines()[-1])
    _ok20 = (isinstance(_a.get("unverify_action_cards"), int)
             and isinstance(_a.get("field_set_cleared_cards"), int)
             and _a.get("cleared_without_unverify") == sorted(set(_a.get("cleared_without_unverify") or []))
             and _a.get("unverify_action_cards", 0) + len(_a.get("cleared_without_unverify") or [])
             <= _a.get("field_set_cleared_cards", 0) + _a.get("unverify_action_cards", 0))
    print(("✅" if _ok20 else "❌") + " ⑳ 撤销覆盖三数自洽（A=unverify 动作 %d｜B=field_set 清空 %d｜C=只有文字 %d）"
          % (_a.get("unverify_action_cards", -1), _a.get("field_set_cleared_cards", -1),
             len(_a.get("cleared_without_unverify") or [])))
    ok += 1 if _ok20 else 0
    fail += 0 if _ok20 else 1
    print("##FIELDSET_DONE pass=%d fail=%d%s" % (ok, fail, _judge_stamp(__file__)))
    return 0 if fail == 0 else 1


def audit():
    """台账全量：verified_by_ag 非空但从未有过 field_set 留痕的卡（AC⑤ 的可反查面）。"""
    cards = {}
    for line in open(REGISTRY, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        d = json.loads(line)
        tid = d.get("id")
        if tid:
            cards[tid] = d          # 末行视图（同 id 最后一行是真值）
    vby = {t: d for t, d in cards.items() if str(d.get("verified_by_ag") or "").strip()}
    no_trace = [t for t, d in vby.items() if not last_field_sets(d, "verified_by_ag")]
    # ★ 陈小九-VP 2026-11-29T00:41 那两行（0643/0647）：note 里有文字标注、**change_history 里没有 unverify 动作**
    #   ⇒ 任何按 action 统计的工具都会把它们读成"从未被撤销过"。
    #   判据（可机检形态）：这两类必须**分开报**，不许只报其中一个：
    #     A. 含 action=='unverify' 的卡数（新动作的真实覆盖）
    #     B. field_set 把 verified_by_ag 清空的卡数（旧形态）
    #     C. B−A = 只有动作痕迹是 field_set、没有 unverify 的卡（历史遗留）
    unv, fsc = [], []
    for t, d in cards.items():
        ch = d.get("change_history") or []
        if any(c.get("action") == "unverify" for c in ch):
            unv.append(t)
        if any(c.get("action") == "field_set" and c.get("field") == "verified_by_ag"
               and (c.get("to") in ("", None)) for c in ch):
            fsc.append(t)
    legacy = sorted(set(fsc) - set(unv))
    print(json.dumps({"view": "末行视图（同 id 取最后一行）", "at": datetime.now(TZ).isoformat(),
                      "cards": len(cards), "verified_by_ag_nonempty": len(vby),
                      "no_field_set_trace": len(no_trace),
                      "ratio": ("%d/%d" % (len(no_trace), len(vby))) if vby else "0/0",
                      "unverify_action_cards": len(unv),
                      "field_set_cleared_cards": len(fsc),
                      "cleared_without_unverify": legacy,
                      # ★ VP 2026-11-29T01:26 §四：**C 只能读作「形状差异」，不读作「撤销量」。**
                      #   C>0 ⇒ 有人做撤销但工具没记动作；C=0 ⇒ 可能没人撤销，也可能撤销被记成别的形状。
                      "coverage_note": ("A=%d｜B=%d｜C=B−A=%d ⇒ 『有文字说明』不等于『有动作』；两个数必须并排报；"
                                        "**C 只读作『形状差异』，不读作『撤销量』**"
                                        % (len(unv), len(fsc), len(legacy))),
                      "sample": sorted(no_trace)[:8]}, ensure_ascii=False))
    return 0


def negctl() -> int:
    """★ 反事实现场（陈方弦 §四 的判据）：**把守卫的方向反过来 ⇒ 对应断言必须变红**。

    为什么需要它：一阶显影剂（assertion ①）只证明"删掉留痕调用 ⇒ 判据红"，
    它证明的是**那一条**判据在工作。而今晚新增的两条守卫（no-op 门的 by/ev、撤销的 unverify）
    还没有各自的反事实：它们有可能"无论件长什么样都绿"。
    ⇒ 这里对每条守卫造一个"它不该容忍"的件，再跑同一条判断，要求它红。
    ★ 判据：负控必须是**反事实**（把守卫的判断方向反掉），不是"换一个输入碰巧也是红"。
    """
    ok = fail = 0

    def chk(name, cond, detail=""):
        nonlocal ok, fail
        if cond:
            ok += 1
            print("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            fail += 1
            print("❌ %s%s" % (name, ("｜" + detail) if detail else ""))

    src = open(TU, encoding="utf-8").read()

    def variant(old, new, tag):
        """造一个变异体：替换一处；替换不中或语法坏 ⇒ None（**不许静默当绿**）。"""
        if old not in src:
            print("  ⚠ 变异锚点未命中(%s)：生产件已变 ⇒ 本格作废" % tag)
            return None
        mutated = src.replace(old, new, 1)
        try:
            ast.parse(mutated)
        except SyntaxError:
            print("  ⚠ 变异体语法坏(%s) ⇒ 本格作废，不许读成绿" % tag)
            return None
        path = os.path.join(ROOT, "tools", ".fs0698_negctl_%s.py" % tag)
        open(path, "w", encoding="utf-8").write(mutated)
        return path

    import tempfile
    sb = tempfile.mkdtemp(prefix="negctl0698-")
    try:
        # 反事实 ①：no-op 门**不把 by/ev 当章** ⇒ `--verified-by ""` 必须又能写出去（洞重现）
        # ★ 自捕（2026-11-29T01:17）：我给 `_DERIVED` 加了 `verified_by_ag_source`，**这条反事实的锚点当场过期**
        #   ⇒ 又一次"位置跟着它上面每一行移动"，这次移动的仍是我刚改的那一行。
        #   ⇒ 锚点改成不含尾部集合的**前缀**：`_DERIVED = {`（只要这个定义还在，就能造出"去掉 by/ev"的变异体）
        v1 = variant('_DERIVED = {"updated_ts", "updated_by", "created_ts", "by", "ev", "verified_by_ag_source"}',
                     '_DERIVED = {"updated_ts", "updated_by", "created_ts", "verified_by_ag_source"}', "derived")
        if not v1:
            # ★ 自捕（00:53）：原写法 `if v1:` 会让"锚点未命中"的格子**从分母里消失** ——
            #   只有名字没有样本的格子，比红更坏：它看起来是"已覆盖"。⇒ 不可测必须算红。
            chk("反事实① 可测（锚点命中）", False, "锚点未命中 ⇒ 本格不可测，不许静默跳过")
        if v1:
            p1 = seed(sb, {"id": "TSK-DEL-9911", "verified_by_ag": "chenzhengqi", "owner_seat": "chenzhengqi"})
            r = run_tu(p1, "--id", "TSK-DEL-9911", "--verified-by", "", tool=v1)
            wrote = len(rows(p1)) > 1
            chk("反事实① 去掉 by/ev 后洞重现（rc=%d、新增行=%s）⇒ 断言⑪ 会因此变红" % (r.returncode, wrote),
                r.returncode == 0 and wrote, "rc=%d rows=%d" % (r.returncode, len(rows(p1))))
            os.remove(v1)

        # 反事实 ②：撤销**不留 unverify**（只留 field_set）⇒ 断言⑩ 必须红
        v2 = variant('        _n_uv = append_unverify(current, new_row, getattr(args, "reason", ""))',
                     '        _n_uv = 0  # 变异：只留 field_set，不留 unverify', "unverify")
        if not v2:
            chk("反事实② 可测（锚点命中）", False, "锚点未命中 ⇒ 本格不可测，不许静默跳过")
        if v2:
            p2 = seed(sb, {"id": "TSK-DEL-9912", "verified_by_ag": "chenzhengqi", "owner_seat": "chenzhengqi"})
            run_tu(p2, "--id", "TSK-DEL-9912", "--clear-verified-by", "--reason", "反事实", tool=v2)
            acts = [h.get("action") for h in (rows(p2)[-1].get("change_history") or [])]
            chk("反事实② 不留 unverify ⇒ change_history 只剩 field_set（断言⑩ 会因此变红）",
                "unverify" not in acts and "field_set" in acts, "actions=%s" % acts)
            os.remove(v2)

        # 反事实 ③：留痕调用整条删掉 ⇒ 值变但无 field_set（断言② 会因此变红）
        v3 = mutate_out_trace(sb, "    _n_fs = append_field_sets(current, new_row)\n")
        if not v3:
            chk("反事实③ 可测（锚点命中）", False, "锚点未命中 ⇒ 本格不可测，不许静默跳过")
        if v3:
            p3 = seed(sb, {"id": "TSK-DEL-9913", "owner_seat": "chenzhengqi"})
            run_tu(p3, "--id", "TSK-DEL-9913", "--verified-by", "陈方弦", tool=v3)
            last = rows(p3)[-1]
            chk("反事实③ 删掉 append_field_sets ⇒ 值变了但无 field_set（断言② 会因此变红）",
                last.get("verified_by_ag") == "陈方弦" and not last_field_sets(last, "verified_by_ag"),
                "vby=%r sets=%d" % (last.get("verified_by_ag"), len(last_field_sets(last))))
            os.remove(v3)
    finally:
        shutil.rmtree(sb, ignore_errors=True)

    print("##NEGCTL_DONE pass=%d fail=%d%s" % (ok, fail, _judge_stamp(__file__)))
    return 0 if fail == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--negctl", action="store_true", help="反事实现场：把每条守卫的方向反过来 ⇒ 对应断言必须红")
    a = ap.parse_args()
    try:
        if a.selftest:
            return selftest()
        if a.audit:
            return audit()
        if a.negctl:
            return negctl()
        print(json.dumps({"rc": 64, "ok": False, "code": "E_ARGS", "why": "给 --selftest 或 --audit"},
                         ensure_ascii=False))
        return 64
    except BaseException as e:                       # noqa: BLE001
        print("##CRASHED %s: %s" % (type(e).__name__, str(e)[:200]))
        print(json.dumps({"rc": 2, "ok": False, "code": "E_MAIN_CRASHED"}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
