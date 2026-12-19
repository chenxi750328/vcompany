#!/usr/bin/env python3
"""调队列收口 · 变异自证（2026-11-25 DP）

现场：VP 亲手跑 STEP 1（派单）时 `dispatch-orchestrator.py:202`
`KeyError: 'status'` 崩掉。三件事叠在一起：

1. `reports/dispatch/queue.jsonl` 里混着派单回执行（`wo/assigned_ag/msg_id/delivery`，无 `status`）
   ⇒ 旧 `load_queue` 把每行都当状态行，`q["status"]` 直接 KeyError。
2. **两套队列**：orchestrator 读写 `reports/dispatch/`，真调度链读 `data/dispatch/` ⇒
   VP 入队的 `TSK-DEL-0532` 进了没人读的死队列。
3. **两份折叠实现**：`dispatch-poll.fold` 有，orchestrator 没有。

修法：`tools/lib-dispatch-queue.py` 做唯一折叠实现；orchestrator 指真队列、只追加不重写。
本文件一阶 5 组 + 二阶/三阶（R-20261211）。
"""
import importlib.util
import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path("/home/cx/dptest")
fails = []


def chk(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  " + str(detail)) if detail != "" else ""))
    if not ok:
        fails.append(name)


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


dq = load(ROOT / "tools/lib-dispatch-queue.py", "dq")
orch = load(ROOT / "tools/dispatch-orchestrator.py", "orch")
ORIG_QUEUE_FILE = orch.QUEUE_FILE   # 被测常量：必须在 monkeypatch 之前取
poll = load(ROOT / "tools/dispatch-poll.py", "poll")

TMP = pathlib.Path(tempfile.mkdtemp(prefix="dq-"))
QF = TMP / "queue.jsonl"

RECEIPT = {"wo": "WO-OLD-1", "assigned_ag": "陈正齐", "by": "陈小九",
           "delivery": "session_send", "msg_id": "m-1", "session_id": "session-x",
           "note": "派单回执（无 status）", "ts": "2026-10-29T16:40:00+08:00"}
STATE_ROW = {"wo_id": "WO-OLD-2", "ag_name": "陈正飞", "status": "pending"}
EVENT_ROWS = [
    {"ev": "enqueue", "task_id": "T-1", "target_seat": "陈正齐", "ts": "2026-11-25T10:00:00+08:00"},
    {"ev": "dispatch", "task_id": "T-1", "target_seat": "陈正齐", "ts": "2026-11-25T10:01:00+08:00"},
    {"ev": "delivered", "task_id": "T-1", "ts": "2026-11-25T10:02:00+08:00"},
]


def write(rows, path=QF):
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


print("【1】混行不崩：回执行（无 status）与状态行混在事件流里，load_queue 必须跳过而不是 KeyError")
write([EVENT_ROWS[0], RECEIPT, STATE_ROW] + EVENT_ROWS[1:])
orch.QUEUE_FILE = QF
items = orch.load_queue()
chk("TC1 load_queue 不崩且只认事件流里的 task", [i["wo_id"] for i in items] == ["T-1"],
    [i["wo_id"] for i in items])


def old_load_queue_and_filter(path):
    """旧实现原样复刻：每行当状态行，然后 q["status"]。"""
    q = []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line:
            q.append(json.loads(line))
    return [x for x in q if x["status"] in ("pending", "waiting")]


try:
    old_load_queue_and_filter(QF)
    old_crashed = None
except KeyError as e:
    old_crashed = str(e)
chk("TC1 负向对照：旧写法在同一份数据上必崩 KeyError（证明区分力）", old_crashed == "'status'", old_crashed)

print("\n【2】单一真源：orchestrator 必须读写 data/dispatch（原来指 reports/dispatch 死队列）")
chk("TC2 QUEUE_FILE = data/dispatch/queue.jsonl",
    str(ORIG_QUEUE_FILE).endswith("data/dispatch/queue.jsonl"), str(ORIG_QUEUE_FILE))
chk("TC2 不再是 reports/dispatch/queue.jsonl", "reports/dispatch/queue.jsonl" not in str(ORIG_QUEUE_FILE),
    str(ORIG_QUEUE_FILE))

print("\n【3】append-only：save_queue 只追加事件，绝不重写（原实现 open(...,'w') 会吃掉历史）")
write(EVENT_ROWS[:1] * 3)                      # 3 条 enqueue 历史
before = QF.read_text(encoding="utf-8")
# 现在 dispatch 事件由 do_send 落（发成功才写）；save_queue 只管 waiting
orch.save_queue([{"wo_id": "T-1", "ag_name": "陈正齐", "status": "waiting"}])
after = QF.read_text(encoding="utf-8")
chk("TC3 历史行一条不少（前缀未被覆盖）", after.startswith(before), after[:80])
chk("TC3 追加了 waiting 事件", after.count('"ev": "waiting"') == 1, after.count('"ev": "waiting"'))
new_rows = dq.read_rows(QF)
chk("TC3 行数只增（3→4）", len(new_rows) == 4, len(new_rows))


def old_save_queue(queue, path):
    """旧实现：整份覆盖。"""
    with open(path, "w", encoding="utf-8") as f:
        for item in queue:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")


p2 = TMP / "q-old.jsonl"
p2.write_text(before, encoding="utf-8")
old_save_queue([{"wo_id": "T-1", "status": "dispatched"}], p2)
chk("TC3 负向对照：旧 save_queue 把 3 条历史吃成 1 条（数据丢失可复现）",
    len(dq.read_rows(p2)) == 1, len(dq.read_rows(p2)))

print("\n【4】折叠语义：queued/dispatched/delivered/waiting 各自成立，终态不被覆盖")
f = dq.fold(EVENT_ROWS)
chk("TC4 enqueue+dispatch+delivered ⇒ delivered（终态胜出）", f["T-1"]["status"] == "delivered", f["T-1"]["status"])
f2 = dq.fold(EVENT_ROWS[:2])
chk("TC4 enqueue+dispatch ⇒ dispatched（非终态，等 delivered）", f2["T-1"]["status"] == "dispatched", f2["T-1"]["status"])
f3 = dq.fold([EVENT_ROWS[0], {"ev": "waiting", "task_id": "T-1", "ts": "x"}])
chk("TC4 waiting ⇒ waiting（下轮仍可派）", f3["T-1"]["status"] == "waiting", f3["T-1"]["status"])
f4 = dq.fold(EVENT_ROWS + [{"ev": "dispatch", "task_id": "T-1", "ts": "later"}])
chk("TC4 delivered 之后再来的 dispatch 不得把终态改回去", f4["T-1"]["status"] == "delivered", f4["T-1"]["status"])
f5 = dq.fold(EVENT_ROWS[:1] + [{"ev": "enqueue", "task_id": "T-1", "ts": "again"}])
chk("TC4 重复 enqueue 把状态推回 queued（心跳修复不许回退）", f5["T-1"]["status"] == "queued", f5["T-1"]["status"])

print("\n【5】收口验证：poll.fold 与 lib.fold 同一输入必须同结果（两份实现 = 迟早漂移）")
chk("TC5 poll.fold(EVENT_ROWS) == lib.fold(EVENT_ROWS)",
    poll.fold(EVENT_ROWS) == dq.fold(EVENT_ROWS),
    poll.fold(EVENT_ROWS) if poll.fold(EVENT_ROWS) != dq.fold(EVENT_ROWS) else "一致")

print("\n【6】真发语义：dry-run 不许写文件；发失败记 failed；发成功才记 dispatch（VP 11:10 抓到的 bug A/B）")
import types


class Args:
    def __init__(self, dry):
        self.dry_run = dry


q6 = TMP / "q6.jsonl"
q6.write_text(json.dumps(EVENT_ROWS[0], ensure_ascii=False) + "\n"
              + json.dumps({"ev": "enqueue", "task_id": "T-9", "target_seat": "陈正齐", "ts": "x"}, ensure_ascii=False) + "\n",
              encoding="utf-8")
orch.QUEUE_FILE = q6
orig_send = orch.send_turn

item = {"wo_id": "T-9", "ag_name": "陈正齐", "seat": "test"}
before6 = q6.read_text(encoding="utf-8")
ok = orch.do_send(item, Args(True))
chk("TC6 dry-run：不发送、不返回成功", ok is False, ok)
chk("TC6 dry-run：文件一字未变（反例：旧实现会写 ev=dispatch）", q6.read_text(encoding="utf-8") == before6,
    q6.read_text(encoding="utf-8")[:60])

orch.send_turn = lambda seat, text, wait_sec=5: (False, None, "rc=4 state=cannot_start")
orch.do_send(item, Args(False))
rows6 = dq.read_rows(q6)
chk("TC7 发送失败 ⇒ 记 failed 而不是 dispatch",
    any(r.get("ev") == "failed" for r in rows6) and not any(r.get("ev") == "dispatch" for r in rows6),
    [r.get("ev") for r in rows6])
chk("TC7 failed 行带 last_error", any("cannot_start" in str(r.get("last_error")) for r in rows6),
    [r.get("last_error") for r in rows6])
chk("TC7 状态回落 failed（不得停在 dispatched）", dq.fold(rows6)["T-9"]["status"] == "failed",
    dq.fold(rows6)["T-9"]["status"])

item2 = {"wo_id": "T-10", "ag_name": "陈正齐", "seat": "test"}
orch.send_turn = lambda seat, text, wait_sec=5: (True, "chat-fixture-1", "rc=2 state=acked_no_reply")
ok2 = orch.do_send(item2, Args(False))
rows7 = dq.read_rows(q6)
chk("TC8 发送成功 ⇒ 返回 True 且写 dispatch 事件", ok2 is True and any(r.get("ev") == "dispatch" for r in rows7),
    [r.get("ev") for r in rows7])
chk("TC8 dispatch 事件必须带 chat_id（否则又成「派了但没发」）",
    any(r.get("ev") == "dispatch" and r.get("chat_id") == "chat-fixture-1" for r in rows7),
    [r.get("chat_id") for r in rows7 if r.get("ev") == "dispatch"])
orch.send_turn = orig_send

print("\n【7】submit 必须真写事件（VP 11:15 第三次跑抓到的 bug C：报 ✅ 入队但队列里没有）")
q7 = TMP / "q7.jsonl"
q7.write_text("", encoding="utf-8")
orch.QUEUE_FILE = q7


class SubmitArgs:
    def __init__(self, wo):
        self.wo = wo
        self.ag = "chenzhengqi"
        self.task = "冒烟"
        self.priority = "low"
        self.by = "DP-test"
        self.dry_run = False


orch.cmd_submit(SubmitArgs("TSK-T-1"))
rows7 = dq.read_rows(q7)
chk("TC9 submit 落了一条 enqueue 事件", len(rows7) == 1 and rows7[0].get("ev") == "enqueue",
    [(r.get("ev"), r.get("task_id")) for r in rows7])
chk("TC9 折叠后 queued 且 target_seat 正确", dq.fold(rows7)["TSK-T-1"]["status"] == "queued"
    and dq.fold(rows7)["TSK-T-1"]["target_seat"] == "陈正齐", dq.fold(rows7).get("TSK-T-1"))

# 负向对照：旧路径（只调 save_queue）在 pending 上什么都不写 ⇒ 正是 bug C
orch.save_queue([{"wo_id": "TSK-T-2", "ag_name": "陈正齐", "status": "pending"}])
chk("TC9 负向对照：只走 save_queue 的 pending 不落盘（bug C 可复现）",
    not any(r.get("task_id") == "TSK-T-2" for r in dq.read_rows(q7)),
    [r.get("task_id") for r in dq.read_rows(q7)])

# 去重：同一 task 再 submit 一次必须被挡（先返回 rc≠0，队列里仍只有 1 条 enqueue）
try:
    orch.cmd_submit(SubmitArgs("TSK-T-1"))
    _rc_dup9 = 0
except SystemExit as e:
    _rc_dup9 = e.code or 0
chk("TC9 重复 submit 退出码 ≠0", _rc_dup9 != 0, _rc_dup9)
chk("TC9 同 task 重复 submit 被去重（enqueue 仍 1 条）",
    sum(1 for r in dq.read_rows(q7) if r.get("task_id") == "TSK-T-1") == 1,
    sum(1 for r in dq.read_rows(q7) if r.get("task_id") == "TSK-T-1"))

print("\n【8】判据①③④ 的**退出码**（只看打印、返回 0 的判据是假判据）")
import subprocess
import types

ro = orch.load_roster()
for k in ("chenzhengqi", "陈正齐", "test", "正齐"):
    ag, cands = orch.resolve_ag(ro, k)
    chk(f"TC10 短名 `{k}` 解析到唯一 ag", ag is not None and ag.get("id") == "chenzhengqi" and not cands,
        (ag or {}).get("id"))
ag_amb, cands_amb = orch.resolve_ag(ro, "陈方")
chk("TC10 反例：有歧义的前缀必须返回 None + 候选列表（不许随便挑一个）",
    ag_amb is None and len(cands_amb) > 1, len(cands_amb))

q8 = TMP / "q8.jsonl"
q8.write_text(json.dumps({"ev": "enqueue", "task_id": "DUP-1", "target_seat": "陈正齐", "ts": "x"},
                         ensure_ascii=False) + "\n", encoding="utf-8")
orch.QUEUE_FILE = q8
try:
    orch.cmd_submit(types.SimpleNamespace(wo="DUP-1", ag="chenzhengqi", task="t", priority="low",
                                          by="test", dry_run=False))
    rc_dup = 0
except SystemExit as e:
    rc_dup = e.code or 0
chk("TC11 判据④：同一 TASK 重复入队 rc≠0（当前 %s）" % rc_dup, rc_dup != 0, rc_dup)

orch.send_turn = lambda seat, text, wait_sec=5: (False, None, "rc=4 state=cannot_start")
q9 = TMP / "q9.jsonl"
q9.write_text(json.dumps({"ev": "enqueue", "task_id": "NAK-1", "target_seat": "陈正齐", "ts": "x"},
                         ensure_ascii=False) + "\n", encoding="utf-8")
orch.QUEUE_FILE = q9
try:
    orch.cmd_dispatch(types.SimpleNamespace(dry_run=False))
    rc_nak = 0
except SystemExit as e:
    rc_nak = e.code or 0
chk("TC12 判据③：发送失败（对方未起 turn）rc≠0（当前 %s）" % rc_nak, rc_nak != 0, rc_nak)
chk("TC12 失败单状态回落 failed 而不是 dispatched",
    dq.fold(dq.read_rows(q9)).get("NAK-1", {}).get("status") == "failed",
    dq.fold(dq.read_rows(q9)).get("NAK-1", {}).get("status"))

print("\n【9】bug D：complete 必须只给本单落终态事件（陈正齐 12:28 复核抓到）")
q10 = TMP / "q10.jsonl"
q10.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [
    {"ev": "enqueue", "task_id": "C-1", "target_seat": "陈正齐", "ts": "t"},
    {"ev": "dispatch", "task_id": "C-1", "chat_id": "chat-x", "ts": "t2"},
    {"ev": "enqueue", "task_id": "OTHER-1", "target_seat": "陈方思", "ts": "t3"},
    {"ev": "waiting", "task_id": "OTHER-1", "target_seat": "陈方思", "ts": "t4"},
]) + "\n", encoding="utf-8")
orch.QUEUE_FILE = q10
orch.cmd_complete(types.SimpleNamespace(wo="C-1", by="test"))
rows10 = dq.read_rows(q10)
fold10 = dq.fold(rows10)
chk("TC13 complete 后本单折叠为终态 completed（不是 delivered，N1）", fold10["C-1"]["status"] == "completed", fold10["C-1"]["status"])
chk("TC13 只追加了 1 条事件，且不是别的单",
    [r.get("ev") for r in rows10[4:]] == ["completed"] and rows10[-1].get("task_id") == "C-1",
    [(r.get("ev"), r.get("task_id")) for r in rows10[4:]])
chk("TC13 反例：别的单行数不变（旧实现会追加 OTHER-1 的 waiting 行）",
    sum(1 for r in rows10 if r.get("task_id") == "OTHER-1") == 2,
    sum(1 for r in rows10 if r.get("task_id") == "OTHER-1"))

print("\n【10】歧义候选不得硬截断：判据必须落在**输出文本**上（陈正齐证伪过我上一版 TC14）")
import contextlib
import io as _io

q11 = TMP / "q11.jsonl"
q11.write_text("", encoding="utf-8")
orch.QUEUE_FILE = q11
_buf = _io.StringIO()
_rc14 = 0
try:
    with contextlib.redirect_stdout(_buf), contextlib.redirect_stderr(_buf):
        orch.cmd_submit(types.SimpleNamespace(wo="AMB-1", ag="陈方", task="t", priority="low",
                                              by="test", dry_run=False))
    _rc14 = 0
except SystemExit as e:
    _rc14 = e.code or 0
_out14 = _buf.getvalue()
chk("TC14 歧义提交 rc≠0", _rc14 != 0, _rc14)
chk("TC14 输出里列出**全部**候选（含最易混的 chenfangzhu-arch）",
    "chenfangzhu-arch" in _out14, [l for l in _out14.splitlines() if "候选" in l or "E_AMBIGUOUS" in l][:1])
chk("TC14 反例：旧实现 cands[:6] 会漏掉该候选（少列即判红）", _out14.count("chenfang") >= 7,
    _out14.count("chenfang"))

print("\n【11】complete 的三条硬约束：状态独立 / 前置校验 / 幂等（陈正齐 N1/N2/N3）")
q12 = TMP / "q12.jsonl"
q12.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [
    {"ev": "enqueue", "task_id": "N-1", "target_seat": "陈正齐", "ts": "t"},
    {"ev": "dispatch", "task_id": "N-1", "chat_id": "c1", "ts": "t2"},
    {"ev": "enqueue", "task_id": "N-2", "target_seat": "陈正齐", "ts": "t3"},
    {"ev": "enqueue", "task_id": "N-3", "target_seat": "陈正齐", "ts": "t4"},
    {"ev": "dispatch", "task_id": "N-3", "chat_id": "c3", "ts": "t5"},
    {"ev": "delivered", "task_id": "N-3", "chat_id": "c3", "ts": "t6"},
]) + "\n", encoding="utf-8")
orch.QUEUE_FILE = q12
orch.cmd_complete(types.SimpleNamespace(wo="N-1", by="test"))
f12 = dq.fold(dq.read_rows(q12))
chk("TC15 N1：dispatched→complete 落 completed（与投递态 delivered 区分）",
    f12["N-1"]["status"] == "completed", f12["N-1"]["status"])

# N4 正例：**已投递**（delivered）的单必须能 complete —— 我上一版只认 dispatched，这条会红
_rc18 = 0
try:
    orch.cmd_complete(types.SimpleNamespace(wo="N-3", by="test"))
except SystemExit as e:
    _rc18 = e.code or 0
chk("TC18 N4：delivered→complete 必须成功（旧版只认 dispatched ⇒ 必红）",
    _rc18 == 0 and dq.fold(dq.read_rows(q12))["N-3"]["status"] == "completed",
    (_rc18, dq.fold(dq.read_rows(q12))["N-3"]["status"]))

_n12 = len(dq.read_rows(q12))
orch.cmd_complete(types.SimpleNamespace(wo="N-1", by="test"))
chk("TC16 N3：重复 complete 幂等，不再追加事件", len(dq.read_rows(q12)) == _n12,
    (len(dq.read_rows(q12)), _n12))
try:
    orch.cmd_complete(types.SimpleNamespace(wo="N-2", by="test"))
    _rc17 = 0
except SystemExit as e:
    _rc17 = e.code or 0
chk("TC17 N2：从未派发的单 complete 必须 rc≠0（禁止伪造投递记录）", _rc17 != 0, _rc17)
chk("TC17 反例：该单状态未被改成任何终态",
    dq.fold(dq.read_rows(q12))["N-2"]["status"] == "queued", dq.fold(dq.read_rows(q12))["N-2"]["status"])

# ═════════ R-20261211 二阶 / 三阶自证 ═════════
def grade(rows):
    """判据本体：这批事件折叠出的状态（用唯一实现 dq.fold）。"""
    return {k: v.get("status") for k, v in dq.fold(rows).items()}


E1 = [dict(reversed(list(r.items()))) for r in EVENT_ROWS]          # 等价：键顺序
E2 = [dict(r, note="无关字段") for r in EVENT_ROWS]                  # 等价：多带字段
E3 = [dict(r, ts=str(r["ts"]).replace("T", " ")) for r in EVENT_ROWS]  # 等价：时间戳写法
NOT_EQ = [EVENT_ROWS[0], EVENT_ROWS[1]]                              # 非等价：少了 delivered

print("\n【二阶】等价改动必须「无区分力」")
b = grade(EVENT_ROWS)
chk("S2-a 等价变异 E1（键顺序）⇒ 判定一致", grade(E1) == b, f"{grade(E1)} vs {b}")
chk("S2-b 等价变异 E2（多带无关字段）⇒ 判定一致", grade(E2) == b, f"{grade(E2)} vs {b}")
chk("S2-c 等价变异 E3（时间戳写法）⇒ 判定一致", grade(E3) == b, f"{grade(E3)} vs {b}")
chk("S2-anchor 锚点：少一条 delivered 必须改判 ⇒ 判据有区分力", grade(NOT_EQ) != b, f"{grade(NOT_EQ)} vs {b}")


def second_order_proof(forced=None):
    g = forced or grade
    no_disc = (g(EVENT_ROWS) == g(E1) == g(E2) == g(E3))
    anchor = (g(NOT_EQ) != g(EVENT_ROWS))
    return {"无区分力": no_disc, "锚点": anchor,
            "结论": "二阶成立" if (no_disc and anchor) else "二阶失败"}


print("\n【三阶】强制出口恒真 / 恒假 ⇒ 二阶自证必须失败")
real = second_order_proof()
chk("S3-a 正常出口：二阶成立", real["结论"] == "二阶成立", real)
ft = second_order_proof(lambda *a, **k: {"T-1": "delivered"})
ff = second_order_proof(lambda *a, **k: {"T-1": "永远红"})
chk("S3-b 出口恒真 ⇒ 二阶必须失败（锚点崩）", ft["结论"] == "二阶失败" and ft["锚点"] is False, ft)
chk("S3-c 出口恒假 ⇒ 二阶必须失败", ff["结论"] == "二阶失败", ff)

import shutil
shutil.rmtree(TMP, ignore_errors=True)
print("\n结果：%s（失败 %d 条）" % ("全部通过" if not fails else "有失败: " + ", ".join(fails), len(fails)))
sys.exit(0 if not fails else 1)
