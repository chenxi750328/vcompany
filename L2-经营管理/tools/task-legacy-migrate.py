#!/usr/bin/env python3
"""task-legacy-migrate.py — V5 §8.3 / §389-M 存量迁移（append-only，不改历史行）

规范依据（docs/04-ops/任务闭环确定性机制_V5.md）：
  §8.3 存量（legacy=true）：保持现状可读；closed 存量不动内容只补 legacy
  §389-M 迁移：对存量各追加一行 —— state 按 §4.1 映射；template 空 → legacy=true, template=LEGACY；
                closed 不动内容只补 legacy；非 closed 且要继续的进 backfill 队列
  §4.1 旧状态映射：open/pending/accepted/awaiting_agreement → proposed
                   ruled → in_progress
                   executed/partial_done → done
                   cancelled/rejected → canceled
                   pending_president → proposed
                   已是 8+2 态的保持原值

为什么必须有这一步：现在全台账 0 条有 spec/state，2 条有 template。
V5 §8.3 规定 legacy 存量「保持现状可读、要流转须先 backfill 补 §3.2」。

⚠ 实现现状（2026-11-22 实测，勿再按规范字面推断）：**没有任何门禁实现 E_LEGACY_NO_SPEC** ——
grep tools/task-update.py / task-gate.py / task-register.py 均不读 legacy 做流转拦截；
task-gate.py 里的 legacy 只是「证据串不可解析计数」，与状态流转无关。
⇒ 标 legacy 当前只有两个效果：①台账可读性标记 ②给 backfill 提供筛选依据。
   它**不冻结**任何单的流转。若将来真要实现拦截，属机制变更，须走 GOV-CHANGE 并配存量解冻方案。

用法：
  python3 tools/task-legacy-migrate.py --dry-run            # 只算，不写
  python3 tools/task-legacy-migrate.py --apply              # 追加迁移事件（每单一行）
  python3 tools/task-legacy-migrate.py --apply --limit 50   # 分批
  python3 tools/task-legacy-migrate.py --report             # 复算：已标 legacy / 待标 / backfill 队列长度
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys

ROOT = "/home/cx/dptest"
sys.path.insert(0, os.path.join(ROOT, "tools"))
import taskstore  # noqa: E402

STATE_MACHINE = {"draft", "proposed", "in_progress", "blocked", "done", "verified", "closed", "canceled"}
LEGACY_MAP = {
    "open": "proposed", "pending": "proposed", "accepted": "proposed",
    "awaiting_agreement": "proposed", "pending_president": "proposed",
    "pending_clarification": "proposed", "ruled_pending_execution": "in_progress",
    "ruled": "in_progress", "executed": "done", "partial_done": "done",
    "cancelled": "canceled", "rejected": "canceled",
}
BACKFILL_QUEUE = os.path.join(ROOT, "reports", "task-backfill-queue.jsonl")
REQUIRED_SPEC = ("acceptance_criteria", "owner_seat", "dedup_key")


def map_state(status: str) -> str:
    s = str(status or "").strip().lower()
    if s in STATE_MACHINE:
        return s
    return LEGACY_MAP.get(s, "proposed")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()

    allrows = taskstore.latest_all() or {}
    # registry 里有、但 data/tasks/<id>.jsonl 不存在的老单（本轮实测 92 条）⇒ 先落种子行，
    # 否则迁移与所有 taskstore 读取都看不见它们（台账 812 / 工具可见 725 的差额来源）
    reg = {}
    try:
        for line in open(os.path.join(ROOT, "data", "task-registry.jsonl"), encoding="utf-8"):
            line = line.strip()
            if line:
                r = json.loads(line)
                t = r.get("id") or r.get("task_id")
                if t:
                    reg[t] = r
    except Exception:
        reg = {}
    seed_needed = [t for t in reg if not os.path.exists(taskstore._path(t)) and t not in allrows]
    if seed_needed:
        if a.apply:
            for t in seed_needed:
                row = dict(reg[t])
                row["ev"] = "migrate-seed"
                row["by"] = "chenxiaojiu/DP(CTO)"
                row["reason"] = "registry-only 存量：落种子行使其可被 taskstore 读取"
                taskstore.append_event(t, row)
            print(json.dumps({"seeded": len(seed_needed)}, ensure_ascii=False))
            allrows = taskstore.latest_all() or {}
        else:
            print(json.dumps({"seed_needed": len(seed_needed), "sample": seed_needed[:5]},
                             ensure_ascii=False))
    todo, already = [], []
    for tid, r in allrows.items():
        if r.get("legacy"):
            already.append(tid)
        else:
            todo.append((tid, r))

    if a.report:
        by_state = collections.Counter(map_state(r.get("status")) for _, r in todo)
        # 口径修正（VP 2026-11-22 指出的矛盾：queue 58 行 vs backfill_needed 0）：
        #   backfill_needed 只数「尚未标 legacy 且缺 §3.2 必填」的单 ⇒ 标完 legacy 后必然为 0，
        #   它衡量的是「迁移还差多少」，不是「队列里有多少条要补」。
        #   queue_rows 才是队列实际行数（M 行的 VP 待办量），两者必须并列输出。
        need_backfill_mark = [tid for tid, r in todo
                              if map_state(r.get("status")) not in ("closed", "canceled")
                              and any(not str(r.get(k) or "").strip() for k in REQUIRED_SPEC)]
        queue_rows = 0
        if os.path.exists(BACKFILL_QUEUE):
            with open(BACKFILL_QUEUE, encoding="utf-8") as f:
                queue_rows = sum(1 for line in f if line.strip())
        allg = taskstore.latest_all() or {}
        queued_unclosed = sum(1 for r in allg.values()
                              if map_state(r.get("status")) not in ("closed", "canceled")
                              and any(not str(r.get(k) or "").strip() for k in REQUIRED_SPEC))
        print(json.dumps({"total": len(allg), "legacy_marked": len(already),
                          "pending_mark": len(todo), "pending_by_state": dict(by_state),
                          "backfill_needed": len(need_backfill_mark),
                          "queue_rows": queue_rows,
                          "queue_rows_note": "backfill_needed 衡量『迁移还差多少』（标完 legacy 后恒为 0）；"
                                             "queue_rows 是队列实际行数=VP 待补量，两者不同口径不可互相替代",
                          "unclosed_missing_spec": queued_unclosed,
                          "backfill_queue_exists": os.path.exists(BACKFILL_QUEUE)},
                         ensure_ascii=False, indent=1))
        return 0

    if not a.apply:
        by_state = collections.Counter(map_state(r.get("status")) for _, r in todo)
        print(json.dumps({"dry_run": True, "total": len(allrows), "legacy_marked": len(already),
                          "would_mark": len(todo), "by_state": dict(by_state),
                          "sample": [(t, r.get("status"), map_state(r.get("status"))) for t, r in todo[:5]]},
                         ensure_ascii=False, indent=1))
        return 0

    batch = todo[: a.limit] if a.limit else todo
    done = 0
    for tid, r in batch:
        st = str(r.get("status") or "").strip().lower()
        ev = {"ev": "migrate", "by": "chenxiaojiu/DP(CTO)",
              "spec": "docs/04-ops/任务闭环确定性机制_V5.md §8.3 + §389-M",
              "reason": "存量无 spec/template ⇒ 标 legacy 只读；closed 只补 legacy，不动内容",
              "legacy": True, "template": r.get("template") or "LEGACY"}
        if st not in ("closed", "canceled"):  # closed/canceled 存量不动内容，只补 legacy
            ev["state"] = map_state(st)
        taskstore.append_event(tid, ev)
        done += 1

    # backfill 队列：非终态且缺 §3.2 必填的，进队列等 VP 认领（M 行：VP 认领队列）
    q = 0
    with open(BACKFILL_QUEUE, "a", encoding="utf-8") as f:
        for tid, r in batch:
            if map_state(r.get("status")) in ("closed", "canceled"):
                continue
            miss = [k for k in REQUIRED_SPEC if not str(r.get(k) or "").strip()]
            if miss:
                f.write(json.dumps({"task_id": tid, "state": map_state(r.get("status")),
                                    "status": r.get("status"), "missing": miss,
                                    "owner": r.get("owner_seat"), "title": str(r.get("title"))[:60],
                                    "queued_at": taskstore._now(), "claim": None},
                                   ensure_ascii=False) + "\n")
                q += 1
    print(json.dumps({"applied": done, "backfill_queued": q,
                      "queue": os.path.relpath(BACKFILL_QUEUE, ROOT)}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
