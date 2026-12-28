#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：队列写入失败时，卡上必须落可机检的 stage_state（陈方瑟 2026-11-28 14:09 §三）。

背景（她判 0661 ③「未验」的理由，我认）：
  旧证据是**沙箱 fixture 的终态快照**：卡 status=pending 是注册初值 ⇒
  「初值 == 期望值」使"失败没改 status"恒真，无法区分"没改"与"本来就是这个值"。

本件改用**差分 + 存在性**证据（不依赖"不变"）：
  A（队列可写）：rc=0，队列 +1 行，卡 stage_state 为空
  B（队列只读）：rc=22，队列 0 行，**卡 stage_state=queue_failed 且 change_history 有 action=stage_state**
  ⇒ 判据是"B 有、A 无"的**存在性差异**，与 status 初值无关。

⚠ 本件两处必须知道的口径（陈方瑟 2026-11-29T00:40 复核时指出，我照收）：
  ① 写侧闸（第二层白名单）**从 CLI 不可达** —— argparse 的 choices 先拦住了。
     它是给"程序化调用 task-update.main()"这条路准备的，属**纯预防**，本件断言只覆盖 CLI 那一层。
  ② `_to = _raw.strip()` 是一次轻度强转：它放行 `" queue_failed "` 吗？**不放行**
     （strip 后虽等于合法值，但 argparse choices 比对的是原串 ⇒ 带空格先被 CLI 拒）。
     保留 strip 的理由：程序化调用方常带尾换行；但它确实是"改写输入"，写在这里免得下一个人以为它原样比对。

三阶：
  一阶 生产：两个沙箱各跑一次真工具，断言上面 A/B 四个量
  二阶 机制：**证明旧路径为什么不行** —— 对同一张裁决卡跑 `task-update --note` ⇒ 被 V2 校验拒（rc≠0）
  三阶 变异：把 B 的队列改回可写 ⇒ B 不再 rc=22（判据对"队列真的失败"敏感）
"""
import json, os, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY_ = sys.executable
OKS, FAILS = [], []


def check(name, cond, detail=""):
    (OKS if cond else FAILS).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else "  ← " + str(detail)[:300]))


def last(path, tid):
    cur = None
    if not os.path.exists(path):
        return None
    for line in open(path, encoding="utf-8"):
        if not line.strip():
            continue
        d = json.loads(line)
        if d.get("id") == tid:
            cur = d
    return cur


NOTE = """【问题】差分判据：队列写入失败时卡上是否落可机检的 stage_state？

【背景】旧证据用终态快照，初值==期望值使判据恒真。

【描述】同一输入分别跑可写与只读队列，比对 stage_state 字段是否存在。

【根因】快照式证据无法区分"没改"与"本来就是这个值"。

【措施】以 B 有 stage_state=queue_failed、A 无 作为判据。

【决策建议】批准把该差分写进 0661 的 AC3。

【要您裁】是否批准把差分判据写进 0661 AC3？

【选项】
A：批准差分判据（推荐）——选后 AC3 变成"B 有/A 无"的机判条款；执行人 陈小九-CTO(DP)。
B：维持快照证据——后果是 AC3 继续恒真不可判；执行人 陈小九-CTO(DP)。

【影响】不裁则 AC3 永久悬空。

【VP 建议】选 A。

【签后效果】0661 可由第二席按差分签字。
"""
OPTS = json.dumps([
    {"label": "A：批准差分判据（推荐）",
     "detail": "选后 AC3 变成 B 有 / A 无的存在性机判；后果是判据不再依赖 status 初值；执行人 陈小九-CTO(DP)。"},
    {"label": "B：维持快照证据",
     "detail": "选后 AC3 保持恒真不可判；后果是这条永久悬空；执行人 陈小九-CTO(DP)。"},
], ensure_ascii=False)


def build(dirpath, readonly_queue):
    rows = [json.loads(l) for l in open(os.path.join(ROOT, "data", "task-registry.jsonl"),
                                        encoding="utf-8") if l.strip()]
    card = {"id": "TSK-DEL-0999", "title": "差分用合成卡（沙箱）", "status": "in_progress",
            "owner_seat": "chenxiaojiu", "created_ts": "2026-11-28T23:00:00+08:00",
            "acceptance_criteria": "差分：队列失败须落 stage_state", "test_cases": ["跑只读队列"],
            "updated_ts": "2026-11-29T00:00:00+08:00",
            "change_history": [{"ts": "2026-11-29T00:00:00+08:00", "action": "status_change",
                                "to": "in_progress"}]}
    with open(os.path.join(dirpath, "task-registry.jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        f.write(json.dumps(card, ensure_ascii=False) + "\n")
    q = os.path.join(dirpath, "president-pending-queue.jsonl")
    open(q, "w").close()
    if readonly_queue:
        os.chmod(q, 0o444)
    return q


def run_stage(sb, title):
    return subprocess.run([PY_, os.path.join(ROOT, "tools", "stage-president-item.py"),
                           "--category", "GATE_SIGNOFF_GAP", "--doc", "TSK-DEL-0999",
                           "--title", title, "--options", OPTS, "--note", NOTE, "--by", "DP",
                           "--sandbox", sb, "--json"],
                          capture_output=True, text=True, timeout=180, cwd=ROOT)


def main():
    base = tempfile.mkdtemp(dir=os.path.dirname(ROOT), prefix="wt-sbq-")
    try:
        A = os.path.join(base, "A")
        B = os.path.join(base, "B")
        os.makedirs(A)
        os.makedirs(B)
        qa = build(A, False)
        build(B, True)
        ra = run_stage(A, "差分A：队列可写时是否只加队列行？")
        rb = run_stage(B, "差分B：队列只读时卡上是否落 stage_state？")
        # ★ 不许写死卡号：本件原来硬编码 TSK-DEC-0700，而沙箱账本是**真台账的快照**，
        #   真台账一往前走（0701/0702 出现），新建卡号就变了 ⇒ 断言读不到自己刚造的卡，
        #   表现为「stage_state 没落」的假红（2026-11-29T01:36 实测踩到）。
        #   正确形状：卡号从工具自己的输出里取 —— 「谁造的谁报号」。
        def _rid(resp):
            try:
                return json.loads((resp.stdout or "").strip().splitlines()[-1]).get("task_id") or \
                       json.loads((resp.stdout or "").strip().splitlines()[-1]).get("stage_id")
            except Exception:
                return None
        rid_a, rid_b = _rid(ra), _rid(rb)
        ca = last(os.path.join(A, "task-registry.jsonl"), rid_a or "")
        cb = last(os.path.join(B, "task-registry.jsonl"), rid_b or "")
        # 两个沙箱都是真账本副本 ⇒ 各自算出的下一个 DEC 号**本来就相同**，
        # 所以这里不许断言 rid_a != rid_b（我第一版这么写，实测翻红——两个独立沙箱重号是正常的，
        # 该断言的是"号在各自的账本里都能查到本卡"，不是"两号不同"）。
        check("A/B 各自从工具输出取到卡号（不写死），且能在各自账本里查到",
              bool(rid_a) and bool(rid_b) and bool(ca) and bool(cb),
              "A=%r B=%r 查得到 A=%s B=%s" % (rid_a, rid_b, bool(ca), bool(cb)))
        print("一阶 生产（域=stage-president-item.py + task-update.py｜对象=两个沙箱）")
        check("A 队列可写 ⇒ rc=0", ra.returncode == 0, ra.stdout[-200:])
        check("A 队列 +1 行", sum(1 for _ in open(qa)) == 1)
        check("A 卡 stage_state 为空（失败标记不得出现在成功路径上）",
              (ca or {}).get("stage_state") in (None, ""), (ca or {}).get("stage_state"))
        check("B 队列只读 ⇒ rc=22", rb.returncode == 22, rb.stdout[-200:])
        check("B 队列 0 行（真失败）", sum(1 for _ in open(os.path.join(B, "president-pending-queue.jsonl"))) == 0)
        check("B 卡 stage_state=queue_failed（★存在性判据，不依赖 status 初值）",
              (cb or {}).get("stage_state") == "queue_failed", (cb or {}).get("stage_state"))
        hist = [h for h in ((cb or {}).get("change_history") or []) if h.get("action") == "stage_state"]
        check("B 卡 change_history 有 action=stage_state 且 to=queue_failed",
              bool(hist) and hist[-1].get("to") == "queue_failed", hist[-1:] or "(无)")

        # ---- ⑥⑦⑧ 陈方瑟 2026-11-29T00:56 加量（我原来只量了四量，漏了台账行数）----
        # 她量到 B 侧台账 **3 行**：注册 / stage_state / note（旧 note 通道又写一遍，且改写卡正文）。
        # 我复现到 2 行（因为我的沙箱卡是裁决卡，note 过不了 V2 ⇒ 第三写被 except 吞掉）
        # ⇒ **同一个 bug 在两种内容上表现不同**：她的能过 V2 所以写进去了，我的不能。
        # 判据因此不能只看 stage_state 有没有值，必须看"变了几个量、几条痕"。
        print("\n二阶a 痕迹条数（同一失败事件必须恰好一条痕，且不许改正文）")
        _rows_b = [json.loads(l) for l in open(os.path.join(B, "task-registry.jsonl"), encoding="utf-8") if l.strip()]
        _mine_b = [x for x in _rows_b if x.get("id") == rid_b]
        _rows_a = [json.loads(l) for l in open(os.path.join(A, "task-registry.jsonl"), encoding="utf-8") if l.strip()]
        _mine_a = [x for x in _rows_a if x.get("id") == rid_a]
        def _events(rows, action):
            """两层数（陈方瑟 2026-11-29T02:02 §二）：
              ① 末行上数 = 末行 change_history 里该 action 的条数
              ② 跨行去重 = 该卡所有行里 (ts, action, by, to, reason) 的唯一集合大小
            ★ 两个数必须同屏：change_history 每行都是**全量快照**，后一行会把前一行的事件重放一遍再追加，
              所以「事件条数」与「末行 ch 长度」是两个量 —— 只有去重后的那个才是"发生过几次"。
            """
            last_row = rows[-1] if rows else {}
            last_n = sum(1 for h in (last_row.get("change_history") or [])
                         if isinstance(h, dict) and h.get("action") == action)
            cross_n = sum(1 for r in rows for h in (r.get("change_history") or [])
                          if isinstance(h, dict) and h.get("action") == action)
            uniq = set()
            for r in rows:
                for h in (r.get("change_history") or []):
                    if isinstance(h, dict) and h.get("action") == action:
                        uniq.add((str(h.get("ts") or h.get("at")), action,
                                  str(h.get("by")), str(h.get("to")), str(h.get("reason"))[:60]))
            return last_n, cross_n, len(uniq)

        _t_st = _events(_mine_b, "stage_state")
        check("⑥ stage_state 只写一次：**末行 %d 条｜跨行（含重放）%d 条｜去重事件 %d 个**"
              "（三层同屏，才不能说成『恰好 1』）" % _t_st,
              _t_st == (1, 1, 1), _t_st)
        # ★ 负控（陈方瑟 2026-11-29T02:02 §四 给的**修前**三行样本）：同一卡同秒 3 行，
        #   末行 ch 里 stage_state 1 条、跨行去重 2 个事件 ⇒ 两层数**必然不同**。
        #   如果 ⑥ 只在一层上数，这组样本下它会绿 —— 而它是 bug 的现场。
        _pre_fix = [
            {"id": "X", "stage_state": None, "change_history": []},
            {"id": "X", "stage_state": "queue_failed",
             "change_history": [{"ts": "2026-11-29T00:56:03", "action": "stage_state", "to": "queue_failed",
                                 "reason": "队列写入失败"}]},
            {"id": "X", "stage_state": "queue_failed",
             "change_history": [{"ts": "2026-11-29T00:56:03", "action": "stage_state", "to": "queue_failed",
                                 "reason": "队列写入失败"},
                                {"ts": "2026-11-29T00:56:03", "action": "note_overwritten", "by": "chenfangse"},
                                {"ts": "2026-11-29T00:56:03", "action": "note", "by": "chenfangse",
                                 "reason": "【stage_state=queue_failed】上台时队列写入失败"}]},
        ]
        _pt = _events(_pre_fix, "stage_state")
        check("⑥负控 修前样本：**末行 %d｜跨行（含重放）%d｜去重事件 %d** ⇒ 三层不同"
              "（只数一层的判据会在它上面绿，而它是 bug 现场）" % _pt,
              _pt == (1, 2, 1), _pt)
        # ⑦ 用她的硬写法：断言「覆盖这件事没发生」，而不是「覆盖的结果长得像不像」
        _cb_ch = [h for h in ((cb or {}).get("change_history") or []) if isinstance(h, dict)]
        _t_no = _events(_mine_b, "note_overwritten")
        check("⑦ 本次运行未发生 note 覆盖：末行 %d｜跨行 %d｜去重 %d（断言『动作缺席』，不判措辞）" % _t_no,
              _t_no == (0, 0, 0), _t_no)
        check("⑦b 本次运行卡上也没有 action=note（机器标记不得走正文通道）",
              not any(h.get("action") == "note" for h in _cb_ch),
              [h.get("action") for h in _cb_ch])
        check("⑧ 台账行数：B == A + 1（只多机器标记那一行）",
              len(_mine_b) == len(_mine_a) + 1, "A=%d B=%d" % (len(_mine_a), len(_mine_b)))

        # ⑦c 全库分档（她 §三 的"全库不存在"，但必须分历史与回归）：
        #   修复时刻 = 867307fd @ 2026-11-29T01:52:55+08:00（我的机器通道去重提交）
        #   ★ 全部历史行不可回溯改（append-only），所以只能分档，不能要求全库为 0。
        _CUTOFF, _CUT_REV = "2026-11-29T01:52:55", "867307fd"
        _hist_rows = _late_rows = 0
        _hist_ev, _late_ev = set(), set()
        _late_ids, _late_stage = set(), set()
        for _ln in open(os.path.join(ROOT, "data", "task-registry.jsonl"), encoding="utf-8"):
            _ln = _ln.strip()
            if not _ln:
                continue
            try:
                _rr = json.loads(_ln)
            except Exception:
                continue
            for h in (_rr.get("change_history") or []):
                if not (isinstance(h, dict) and h.get("action") == "note_overwritten"):
                    continue
                _ts = str(h.get("ts") or h.get("at") or "")
                _key = (_ts, str(h.get("by")), str(h.get("reason"))[:60], str(_rr.get("id")))
                if _ts >= _CUTOFF:
                    _late_rows += 1
                    _late_ev.add(_key)
                    _late_ids.add(_rr.get("id"))
                    if "【stage_state=" in str(h.get("reason") or "") or _rr.get("stage_state") in (
                            "queue_failed", "queue_ok"):
                        _late_stage.add(_rr.get("id"))
                else:
                    _hist_rows += 1
                    _hist_ev.add(_key)
        print("     ⑦c 全库 note_overwritten @%s：修复前 %d 行 / %d 个事件（历史，append-only 不可回溯）"
              "｜修复后 %d 行 / **%d 个事件**，涉及 %s"
              % (_CUT_REV, _hist_rows, len(_hist_ev), _late_rows, len(_late_ev), sorted(_late_ids)))
        check("⑦c 修复后**没有**『机器标记走 note 通道』的覆盖（stage 前缀 / 卡带 stage_state）",
              not _late_stage, sorted(_late_stage))
        print("     ★ 修复后那 %d 个事件若属正常 note 改写（by= 别的席位、reason 为空）则是另一族，"
              "不属于本判据；如出现 stage 前缀 ⇒ 本格翻红。" % len(_late_ev))

        print("\n二阶 机制（证明旧路径为什么不行：裁决卡 note 过 V2 校验）")
        r_note = subprocess.run([PY_, os.path.join(ROOT, "tools", "task-update.py"),
                                 "--id", rid_b, "--note", "【stage_state=queue_failed】测试",
                                 "--reason-msg", "复现旧路径"],
                                capture_output=True, text=True, timeout=60, cwd=ROOT,
                                env=dict(os.environ, TASK_REGISTRY=os.path.join(B, "task-registry.jsonl")))
        check("旧路径（--note 写标记）在裁决卡上被拒 ⇒ rc≠0 且报 RUL_V2_REJECTED",
              r_note.returncode != 0 and "RUL_V2_REJECTED" in (r_note.stdout + r_note.stderr),
              "rc=%s out=%s" % (r_note.returncode, (r_note.stdout or "")[-160:]))
        check("⇒ 所以标记必须走机器通道 --mark-stage-state（不受正文校验管辖）",
              "--mark-stage-state" in open(os.path.join(ROOT, "tools", "stage-president-item.py"),
                                           encoding="utf-8").read())

        # ---- 值域闸（陈方瑟 2026-11-29T00:38：不签的唯一理由）----
        # 上面六条测的是"正确的值写进去了"，没测"错误的值写不进去"。
        # 值域不约束时，手误 queue-failed / Queue_Failed 会写侧成功、读侧静默不匹配 ⇒ 判据永远不触发。
        print("\n二阶b 值域闸（测『错误的值写不进去』，不只『正确的值写得进去』）")
        env_b = dict(os.environ, TASK_REGISTRY=os.path.join(B, "task-registry.jsonl"))
        r_bad = subprocess.run([PY_, os.path.join(ROOT, "tools", "task-update.py"),
                                "--id", rid_b, "--mark-stage-state", "queue-failed"],
                               capture_output=True, text=True, timeout=60, cwd=ROOT, env=env_b)
        check("未知值 queue-failed ⇒ rc≠0（不许写进去）", r_bad.returncode != 0, r_bad.returncode)
        check("未知值 ⇒ 报文里点名允许值（读者不必去读源码猜）",
              "queue_failed" in (r_bad.stdout + r_bad.stderr),
              (r_bad.stdout or r_bad.stderr or "")[-160:])
        _after = last(os.path.join(B, "task-registry.jsonl"), rid_b or "") or {}
        check("未知值 ⇒ 卡上 stage_state 未变成 queue-failed",
              _after.get("stage_state") != "queue-failed", _after.get("stage_state"))
        r_good = subprocess.run([PY_, os.path.join(ROOT, "tools", "task-update.py"),
                                 "--id", rid_b, "--mark-stage-state", "queue_failed"],
                                capture_output=True, text=True, timeout=60, cwd=ROOT, env=env_b)
        check("已知值 queue_failed ⇒ rc=0（闸不是把正确值也拦掉）",
              r_good.returncode == 0 and json.loads((r_good.stdout or "{}").strip().splitlines()[-1]).get("stage_state") == "queue_failed",
              "rc=%s %s" % (r_good.returncode, (r_good.stdout or "")[-160:]))

        print("\n三阶 变异：把 B 的队列改回可写")
        os.chmod(os.path.join(B, "president-pending-queue.jsonl"), 0o644)
        rb2 = run_stage(B, "差分B2：队列改回可写后是否还能失败？")
        check("变异后 B 不再 rc=22（判据对『队列真的失败』敏感）", rb2.returncode != 22, rb2.returncode)

        # 变异体2：把 choices 去掉（回到"值域无界"）⇒ 二阶b 的第一条必须翻红。
        # ★ 变异体必须落在 tools/ **同目录**（task-update 顶部 import 同目录模块），用到即删。
        src = open(os.path.join(ROOT, "tools", "task-update.py"), encoding="utf-8").read()
        mut = src.replace("default=None, choices=list(STAGE_STATE_ENUM),", "default=None,", 1)
        mut = mut.replace("        if _to not in STAGE_STATE_ENUM:", "        if False:", 1)
        assert mut != src, "变异体未生成"
        mp = os.path.join(ROOT, "tools", "_mut-tu-%d.py" % os.getpid())
        open(mp, "w", encoding="utf-8").write(mut)
        try:
            r_mut = subprocess.run([PY_, mp, "--id", rid_b,
                                    "--mark-stage-state", "queue-failed"],
                                   capture_output=True, text=True, timeout=60, cwd=ROOT, env=env_b)
        finally:
            try:
                os.remove(mp)
            except OSError:
                pass
        check("变异体（删掉 choices + 白名单）下未知值被接受 ⇒ 值域断言会翻红",
              r_mut.returncode == 0, "rc=%s %s" % (r_mut.returncode, (r_mut.stdout or r_mut.stderr or "")[-120:]))
    finally:
        shutil.rmtree(base, ignore_errors=True)

    print("\n判定：✅%d ❌%d" % (len(OKS), len(FAILS)))
    print("合计", "三阶全过" if not FAILS else "有断言失败")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
