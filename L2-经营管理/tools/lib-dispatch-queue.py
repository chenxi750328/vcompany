#!/usr/bin/env python3
"""调队列：**唯一**的事件折叠实现（2026-11-25 DP）。

为什么有这个文件
----------------
2026-11-25 11:00 VP 亲手跑 STEP 1（派单）时，`dispatch-orchestrator.py:202`
`KeyError: 'status'` 崩掉。查下去是三件事叠在一起：

1. **同一份文件混了两种行**：`reports/dispatch/queue.jsonl` 里既有状态行
   （`wo_id/status`），又有派单回执行（`wo/assigned_ag/msg_id/delivery`，**没有 status**）
   ⇒ `q["status"]` 直接 KeyError。
2. **两套队列并存**：orchestrator 读写 `reports/dispatch/queue.jsonl`，
   而真实调度链（`dispatch-poll.py`、心跳、`sched-health.py`）读的是
   `data/dispatch/queue.jsonl` 的 append-only 事件流 ⇒ VP 入队的单子进了死胡同。
3. **两份折叠实现**：poll 有 `fold()`，orchestrator 没有，于是各写各的。

本文件是 2、3 的收口：**一份折叠 + 一个队列**。`dispatch-poll.fold` 与
`dispatch-orchestrator.load_queue` 都从这里取语义，避免再漂移。

事件语义（append-only，写进去不再改）
------------------------------------
| ev | 含义 | 对状态的影响 |
|---|---|---|
| `enqueue` | 入队（poll/orchestrator 都可写） | `queued`（**重复入队也要推回 queued**，2026-11-25 心跳修复） |
| `delivered` | 已投到目标会话 | `delivered`（终态） |
| `failed` / `dead_target` | 投递失败 | 同名（终态） |
| `waiting` | 派单器判定需排队（槽位/同 AG 在跑）；或 TSK-DEL-0570 ① 目标会话睡着（ag-chat rc=3 not_acked） | `waiting`（**非终态**，下轮还可派，**不计失败、不进告警**） |
| `abandoned` | TSK-DEL-0570 ④ 重试上限到达 / 人工放弃（`--give-up`） | `abandoned`（终态；failed/dead_target 可**升级**到它：「还在重试」→「已放弃」，告警口径据此区分） |
| `dispatch` | 派单器已派发 | `dispatched`（**非终态**，等 delivered） |

不认识的行（历史状态行、回执行）一律**跳过**，不抛异常 —— 判据不得因为
「文件里混进了别种行」而崩，这正是本文件存在的理由。
"""
import json
import os
import pathlib

QUEUE_FILE = pathlib.Path("/home/cx/dptest/data/dispatch/queue.jsonl")

TERMINAL = ("delivered", "completed", "failed", "dead_target", "cancelled", "abandoned")
# 2026-11-25 DP（陈正齐 12:35 复核 N1）：delivered 原来一词双义——
# A「dispatch 投出去了，还没人干活」与 B「complete 跑过了」折叠结果相同，
# 导致 `status == delivered` 作为"complete 成功"的判据在投递后、动工前就成立（R-20261211：判据不得靠巧合成立）。
# 现在 B 单独成态 completed。
# 事件 → 状态。delivered/failed/dead_target 之外的事件只覆盖 queued 系状态，
# 不会把终态改回去（终态一旦成立就不再回退，除 enqueue 重新排队）。
# TSK-DEL-0570 ④（VP 2026-11-27：「放弃」不写进数据 ⇒「失败」永远读成「待重试」）：
# abandoned 是新终态，且允许从 failed/dead_target **升级**过去（终态升级，不是回退）；
# delivered/completed/cancelled 不允许被 abandoned 覆盖（已投/已完成的卡不叫「放弃」，--give-up 直接拒绝）。
EV_TO_STATUS = {
    "cancelled": "cancelled",
    "delivered": "delivered",
    "completed": "completed",
    "failed": "failed",
    "dead_target": "dead_target",
    "dispatch": "dispatched",
    "waiting": "waiting",
    "abandoned": "abandoned",
}


def read_rows(path=None):
    """读全部行；坏行跳过（append-only 文件里可能有半行）。"""
    p = pathlib.Path(path or QUEUE_FILE)
    if not p.exists():
        return []
    rows = []
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def fold(events):
    """事件折叠 → {task_id: item}。语义与 dispatch-poll.fold 逐字一致（本文件是唯一实现）。"""
    items = {}
    for e in events:
        tid = e.get("task_id") or ""
        if not tid:
            continue                      # 回执行/状态行没有 task_id ⇒ 跳过，不崩
        if e.get("ev") == "enqueue":
            items.setdefault(tid, {"task_id": tid, "status": "queued", "attempts": 0,
                                   "enqueued_at": e.get("ts"), "last_error": None})
            it = items[tid]
            # 再次入队 = 重新排队（与「历史上投过没有」无关）。
            it["status"] = "queued"
            it["attempts"] = 0
            it["enqueued_at"] = e.get("ts")
            it.update({k: e.get(k) for k in ("target_seat", "session_id", "spec_hash", "note",
                                             "attempt_epoch", "lease_until")
                       if e.get(k)})
            # 新一轮尝试：清掉上一轮留下的"迟到计数"，epoch 以本轮为准
            if e.get("attempt_epoch") is not None:
                it.pop("stale_delivered", None)
                it["attempt_epoch"] = e["attempt_epoch"]
        elif tid in items:
            it = items[tid]
            ev = e.get("ev")
            if ev in EV_TO_STATUS:
                # 终态不被派单/排队事件覆盖；但 enqueue 之上可以重新流转
                # TSK-DEL-0570 ④：两条新增的「可覆盖终态」流转——
                # waiting：failed（还在重试）→ waiting（目标睡着了，下轮再叫）。rc=3 重试路径：
                #   旧代码 0566 式 failed 卡（rc=3 被记成 failed）下一轮必须能读回 waiting，
                #   否则告警既修不好也关不掉 ⇒ 噪声源（VP 2026-11-27 口径）。
                # abandoned：failed/dead_target → abandoned（重试耗尽 / 人工放弃，终态升级）。
                # delivered/completed 不被 waiting/abandoned 覆盖；abandoned 不覆盖 cancelled。
                _prev = it.get("status")
                _allowed = (_prev not in TERMINAL
                            or ev in ("delivered", "completed")
                            or (ev == "waiting" and _prev == "failed")
                            or (ev == "abandoned" and _prev in ("failed", "dead_target")))
                if _allowed:
                    it["status"] = EV_TO_STATUS[ev]
            it["attempts"] = e.get("attempts", it.get("attempts", 0))
            it["last_error"] = e.get("last_error")
            it["last_ts"] = e.get("ts")
            if ev == "dispatch":
                it["dispatched_at"] = e.get("ts")

            # ── 预约/租约（架构席条件②）────────────────────────────────────
            # epoch 是"第几次尝试"，由 enqueue/abandoned 携带；delivered 必须带当期 epoch 才算数，
            # 否则 at-least-once 下迟到的旧结果会把"已重派"的当期冒充当已投成 ⇒ 静默丢单。
            cur_epoch = int(it.get("attempt_epoch") or 0)
            ev_epoch = e.get("attempt_epoch")
            try:
                ev_epoch = int(ev_epoch) if ev_epoch is not None else None
            except (TypeError, ValueError):
                ev_epoch = None

            if ev == "enqueue" and ev_epoch:
                it["attempt_epoch"] = ev_epoch
                if e.get("lease_until"):
                    it["lease_until"] = e.get("lease_until")
                it.pop("stale_delivered", None)
            elif ev == "abandoned":
                if ev_epoch:
                    it["attempt_epoch"] = ev_epoch
                it["reap_reason"] = e.get("reap_reason")
                it["abandoned_epoch"] = ev_epoch
            elif ev == "delivered":
                stale = ev_epoch is not None and cur_epoch and ev_epoch < cur_epoch
                if stale:
                    # 旧 epoch 的迟到结果：留痕、不改当期状态（否则会当"已投过"不再派）
                    it["stale_delivered"] = int(it.get("stale_delivered") or 0) + 1
                    it["last_stale_epoch"] = ev_epoch
                    it["status"] = "queued" if it.get("status") == "delivered" else it.get("status")
                else:
                    it["delivered_epoch"] = ev_epoch
                    if it.get("abandoned_epoch") is not None and \
                            (ev_epoch is None or ev_epoch == it.get("abandoned_epoch")):
                        it["revoked_abandoned"] = True
    return items


def append(event, path=None):
    """追加一条事件（flock 串行，绝不重写整份文件）。"""
    p = pathlib.Path(path or QUEUE_FILE)
    p.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(event, ensure_ascii=False) + "\n"
    with open(p, "a", encoding="utf-8") as f:
        try:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        except Exception:
            pass
        f.write(line)
        f.flush()
        try:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
    return event
