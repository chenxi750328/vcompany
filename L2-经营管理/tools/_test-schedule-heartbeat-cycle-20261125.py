#!/usr/bin/env python3
"""周期心跳「假触发」修复 · 变异自证（2026-11-25 DP）

现场：STEP0-HEARTBEAT 登记表记了 3 次 schedule-fired（03:44 / 04:17 / 04:49），
但队列只有 1 条投递 —— 后两次**只写了"触发"，没投**。心跳静默死了 85 分钟，
而 `--open` 与登记表都显示「上次入队 19s 前」。这就是我说的「沉默的通过」。

根因：`queued_duplicate()` 把 `delivered` 也算「未终结」，所以周期任务第一次投递成功后，
每一轮都被判重跳过；而跳过分支写的是 `schedule-fired`（冒充触发），`fold_schedule`
据此推进 `last_enqueue_ts` ⇒ 判据自己把自己弄绿了。

本文件四组断言 + 一组负向对照，全部在 /tmp 夹具里跑（DISPATCH_SCHEDULE / DISPATCH_QUEUE）。
"""
import importlib.util
import json
import os
import pathlib
import shutil
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix="hb-cycle-")
os.environ["DISPATCH_SCHEDULE"] = os.path.join(TMP, "schedule.jsonl")
os.environ["DISPATCH_QUEUE"] = os.path.join(TMP, "queue.jsonl")
pathlib.Path(os.environ["DISPATCH_SCHEDULE"]).write_text("", encoding="utf-8")
pathlib.Path(os.environ["DISPATCH_QUEUE"]).write_text("", encoding="utf-8")

ROOT = pathlib.Path("/home/cx/dptest")
spec = importlib.util.spec_from_file_location("dp", str(ROOT / "tools/dispatch-poll.py"))
dp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dp)

fails = []


def chk(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  " + str(detail)) if detail != "" else ""))
    if not ok:
        fails.append(name)


TID = "HB-FIXTURE"
SID = "session-fixture-0001"
ENTRY = {"task_id": TID, "session_id": SID, "every_sec": 1800,
         "target_seat": "陈小九-CTO", "enabled": True}
T1 = "2026-11-25T03:44:17+08:00"   # 第一次投递
T2 = "2026-11-25T04:17:01+08:00"   # 下一轮（33 分钟后）
T3 = "2026-11-25T04:20:00+08:00"   # 同一轮内再触发

# 夹具：登记一行 + 第一次投递（spec_hash 为空，与现场旧数据一致）+ delivered
pathlib.Path(os.environ["DISPATCH_SCHEDULE"]).write_text(
    json.dumps({"ev": "schedule", "task_id": TID, "session_id": SID, "every_sec": 1800,
                "target_seat": "陈小九-CTO", "enabled": True, "ts": T1}, ensure_ascii=False) + "\n"
    # 现场 03:44 那轮本来就同时写了 fired 行 —— 夹具必须一致，否则 fired/enq 对不上是我的夹具不真实
    + json.dumps({"ev": "schedule-fired", "task_id": TID, "ts": T1}, ensure_ascii=False) + "\n",
    encoding="utf-8")
with open(os.environ["DISPATCH_QUEUE"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"ev": "enqueue", "task_id": TID, "session_id": SID,
                        "target_seat": "陈小九-CTO", "ts": T1}, ensure_ascii=False) + "\n")
    f.write(json.dumps({"ev": "delivered", "task_id": TID, "session_id": SID,
                        "ts": T1}, ensure_ascii=False) + "\n")

print("【0】负向对照：确认旧逻辑在这份夹具上**真的会跳过**（证明下面测的是同一个病）")
old_dup = dp.queued_duplicate(dp.load_events(), TID, SID)          # 旧调用：不带 spec_hash
chk("TC0 旧调用判为重复（delivered 被当未终结）⇒ 旧代码必然跳过不投", bool(old_dup),
    (old_dup or {}).get("status"))


def fire_at(ts, entry=ENTRY):
    dp.now = lambda: ts
    dp.schedule_due = lambda nowdt=None: [dict(entry)]
    return dp.schedule_fire()


def queue_rows():
    return [json.loads(x) for x in open(os.environ["DISPATCH_QUEUE"], encoding="utf-8") if x.strip()]


def sched_rows():
    return [json.loads(x) for x in open(os.environ["DISPATCH_SCHEDULE"], encoding="utf-8") if x.strip()]


print("\n【1】跨轮：距上次投递 33 分钟（>=1800s）⇒ 必须**真的再入队**")
before = len([r for r in queue_rows() if r.get("ev") == "enqueue"])
n = fire_at(T2)
after = [r for r in queue_rows() if r.get("ev") == "enqueue"]
new = after[before:]
chk("TC1 返回 n=1（触发了）", n == 1, n)
chk("TC1 队列新增 1 条 enqueue", len(new) == 1, len(new))
chk("TC1 新入队带本轮 cycle 指纹", bool(new) and str(new[0].get("spec_hash", "")).startswith("cycle-"),
    new[0].get("spec_hash") if new else None)
chk("TC1 登记表写 schedule-fired（真投了才写）",
    any(r.get("ev") == "schedule-fired" and r.get("ts") == T2 for r in sched_rows()),
    [r.get("ev") for r in sched_rows()][-2:])

print("\n【2】同轮：同一周期窗口内再触发 ⇒ 去重仍然生效，但**不许冒充 fired**")
n2 = fire_at(T3)
skips = [r for r in sched_rows() if r.get("ev") == "schedule-skipped"]
chk("TC2 返回 n=0（本轮已入队，不重复投）", n2 == 0, n2)
chk("TC2 写的是 schedule-skipped 而不是 schedule-fired",
    len(skips) == 1 and not any(r.get("ev") == "schedule-fired" and r.get("ts") == T3 for r in sched_rows()),
    [r.get("ev") for r in sched_rows()][-2:])

print("\n【3】判据不再假报：last_enqueue_ts 只能由**真入队**推进")
cur = dp.fold_schedule(dp.load_schedule())
last = cur[TID]["last_enqueue_ts"]
chk("TC3 last_enqueue_ts = 最后一次真入队时刻", last == T2, f"{last}（期望 {T2}）")
chk("TC3 跳过行没有把时间戳往前推", last != T3, last)

print("\n【4】连续两轮都要投（这不是一次性修复）")
T4 = "2026-11-25T05:00:00+08:00"
n3 = fire_at(T4)
enq = [r for r in queue_rows() if r.get("ev") == "enqueue"]
fired = [r for r in sched_rows() if r.get("ev") == "schedule-fired"]
chk("TC4 第三轮仍投（enqueue 累计 3 条）", len(enq) == 3, len(enq))
chk("TC4 三轮指纹互不相同", len({r.get("spec_hash") for r in enq}) == 3, [r.get("spec_hash") for r in enq])
chk("TC4 fired 累计 3 条（每次真投各一条）", len(fired) == 3, len(fired))

print("\n【5】现场映射：把真实 STEP0-HEARTBEAT 的形态套进夹具，验证同样的三次触发应有三次投递")
chk("TC5 真实场景里 3 次 fired 只对应 1 条 delivered ⇒ 修复前必假；修复后 3:3",
    len(fired) == len(enq) == 3, f"fired={len(fired)} enq={len(enq)}")


print("\n【6】第二处根因：再次入队必须把状态推回 queued（否则投递循环判「已投」跳过）")
EV = [
    {"ev": "enqueue", "task_id": TID, "session_id": SID, "ts": T1},
    {"ev": "delivered", "task_id": TID, "session_id": SID, "ts": T1},
    {"ev": "enqueue", "task_id": TID, "session_id": SID, "spec_hash": "cycle-9", "ts": T2},
]
it = dp.fold(EV)[TID]
chk("TC6 已投过的任务再次入队 ⇒ fold 状态 = queued", it.get("status") == "queued", it.get("status"))
chk("TC6 且 spec_hash 取最新一次入队", it.get("spec_hash") == "cycle-9", it.get("spec_hash"))


def old_fold(events):
    """旧实现原样复刻：setdefault 之后不再动 status ⇒ 再入队也停在上一次结果。"""
    items = {}
    for e in events:
        tid = e.get("task_id") or ""
        if not tid:
            continue
        if e.get("ev") == "enqueue":
            items.setdefault(tid, {"task_id": tid, "status": "queued", "attempts": 0,
                                   "enqueued_at": e.get("ts"), "last_error": None})
            items[tid].update({k: e.get(k) for k in ("target_seat", "session_id", "spec_hash", "note") if e.get(k)})
        elif tid in items:
            it = items[tid]
            it["status"] = e.get("ev") if e.get("ev") in ("delivered", "failed", "dead_target") else it["status"]
    return items


old_status = old_fold(EV)[TID].get("status")
chk("TC7 负向对照：旧实现同一输入 ⇒ 状态仍是 delivered（证明修复点有区分力）",
    old_status == "delivered", old_status)

# ═════════ R-20261211 二阶 / 三阶自证（2026-11-25 DP 补）═════════
# 一阶（上面 TC0~TC7）证明的是「坏实现会红」。
# 二阶要证明「文本变、语义不变 ⇒ 判定不变（判据无区分力）」——但**必须带锚点**：
#   同一条判据对**非等价**变异（旧实现）必须改判，否则一个恒真的出口也能蒙过二阶。
# 三阶要证：把判定出口强制恒真/恒假 ⇒ 二阶自证必须失败。

def grade(events, use_old=False):
    """判据本体：用**真实函数**（dp.fold / 旧实现复刻）算这条数据的状态与指纹。"""
    f = old_fold(events) if use_old else dp.fold(events)
    it = f.get(TID, {})
    return (it.get("status"), it.get("spec_hash"))


E0 = [
    {"ev": "enqueue", "task_id": TID, "session_id": SID, "ts": T1},
    {"ev": "delivered", "task_id": TID, "session_id": SID, "ts": T1},
    {"ev": "enqueue", "task_id": TID, "session_id": SID, "spec_hash": "cycle-9", "ts": T2},
]
# 等价变异 E1：字段顺序不同（JSON 语义不变）
E1 = [
    {"ts": T1, "session_id": SID, "task_id": TID, "ev": "enqueue"},
    {"ts": T1, "session_id": SID, "task_id": TID, "ev": "delivered"},
    {"ts": T2, "spec_hash": "cycle-9", "session_id": SID, "task_id": TID, "ev": "enqueue"},
]
# 等价变异 E2：多带无关字段（note / hostname），判据不该因此改判
E2 = [dict(e, note="与判定无关", hostname="node-a") for e in E0]
# 等价变异 E3：时间戳写法不同但仍是同一轮（判据只看 status/spec_hash）
E3 = [dict(e, ts=str(e["ts"]).replace("T", " ")) for e in E0]

print("\n【二阶】等价改动必须「无区分力」（判定结果不许变）")
base = grade(E0)
chk("S2-a 等价变异 E1（字段顺序）⇒ 判定与基线一致",
    grade(E1) == base, f"E1={grade(E1)} base={base}")
chk("S2-b 等价变异 E2（多带无关字段）⇒ 判定与基线一致",
    grade(E2) == base, f"E2={grade(E2)} base={base}")
chk("S2-c 等价变异 E3（时间戳写法）⇒ 判定与基线一致",
    grade(E3) == base, f"E3={grade(E3)} base={base}")
# 锚点：非等价变异必须改判，否则「无区分力」是空话
chk("S2-anchor 锚点：非等价变异（旧实现）必须改判 ⇒ 判据确实有区分力",
    grade(E0, use_old=True) != base, f"旧={grade(E0, use_old=True)} 新={base}")


def second_order_proof(forced=None):
    """二阶自证：等价不变 + 锚点成立。forced 用来模拟「判定出口恒真/恒假」。"""
    g = forced or grade
    no_discrimination = (g(E0) == g(E1) == g(E2) == g(E3))
    anchor = (g(E0, use_old=True) != g(E0))
    return {"无区分力": no_discrimination, "锚点": anchor,
            "结论": "二阶成立" if (no_discrimination and anchor) else "二阶失败"}


print("\n【三阶】强制判定出口恒真 / 恒假 ⇒ 二阶自证必须失败")
real = second_order_proof()
chk("S3-a 正常出口：二阶成立（无区分力 + 锚点）",
    real["结论"] == "二阶成立", real)
forced_true = second_order_proof(lambda *a, **k: ("queued", "cycle-9"))
forced_false = second_order_proof(lambda *a, **k: ("永远红", None))
chk("S3-b 出口恒真 ⇒ 二阶自证必须失败（锚点崩）",
    forced_true["结论"] == "二阶失败" and forced_true["锚点"] is False, forced_true)
chk("S3-c 出口恒假 ⇒ 二阶自证同样必须失败",
    forced_false["结论"] == "二阶失败" and forced_false["锚点"] is False, forced_false)

shutil.rmtree(TMP, ignore_errors=True)
print("\n结果：%s（失败 %d 条）" % ("全部通过" if not fails else "有失败: " + ", ".join(fails), len(fails)))
sys.exit(0 if not fails else 1)
