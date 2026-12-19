#!/usr/bin/env python3
"""task-registry-sync.py — 把 registry 里较新的行补进 data/tasks/<id>.jsonl（append-only）

背景（2026-11-22 实测）：registry 与单文件两份台账已分叉 145 单（18%），
单文件停更、registry 继续写 ⇒ 所有走 taskstore 的工具（含本次 legacy 迁移的 state 映射）
读到的是旧状态。典型：TSK-DEL-0222 单文件 in_progress，registry 已是 blocked。

做法：只追加 registry 中 ts 晚于单文件最后一行的行（原样搬，标 ev=registry-sync），
然后按 §4.1 重算 state 并追加一行 migrate-state，使两份视图一致。不改任何历史行。

用法：
  python3 tools/task-registry-sync.py --dry-run
  python3 tools/task-registry-sync.py --apply
"""
import argparse, json, os, sys
sys.path.insert(0, "/home/cx/dptest/tools")
import taskstore

ROOT = "/home/cx/dptest"
STATE_MACHINE = {"draft","proposed","in_progress","blocked","done","verified","closed","canceled"}
LEGACY_MAP = {"open":"proposed","pending":"proposed","accepted":"proposed","awaiting_agreement":"proposed",
  "pending_president":"proposed","pending_clarification":"proposed","ruled_pending_execution":"in_progress",
  "ruled":"in_progress","executed":"done","partial_done":"done","cancelled":"canceled","rejected":"canceled"}

def map_state(s):
    s = str(s or "").strip().lower()
    return s if s in STATE_MACHINE else LEGACY_MAP.get(s, "proposed")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    reg = {}
    for line in open(os.path.join(ROOT, "data", "task-registry.jsonl"), encoding="utf-8"):
        line = line.strip()
        if line:
            r = json.loads(line); i = r.get("id") or r.get("task_id")
            if i: reg.setdefault(i, []).append(r)
    work = []
    for tid, rows in reg.items():
        frows = taskstore.read_task(tid)
        if not frows: continue
        stat = [x for x in frows if x.get("status")]
        # ts 不可比（本轮种子行 ts 更新）⇒ 以「最后状态是否一致」为判据
        if stat and str(stat[-1].get("status")) == str(rows[-1].get("status")):
            continue
        work.append((tid, [rows[-1]], rows[-1]))
    if not a.apply:
        print(json.dumps({"dry_run": True, "tasks": len(work),
            "rows_to_append": sum(len(n) for _, n, _ in work),
            "sample": [(t, len(n), r.get("status")) for t, n, r in work[:5]]}, ensure_ascii=False, indent=1))
        return 0
    n_rows = n_state = 0
    for tid, newer, last in work:
        for r in newer:
            row = dict(r); row["ev"] = "registry-sync"
            row["by"] = "chenxiaojiu/DP(CTO)"
            row["reason"] = "补 registry 较新行到单文件（两份台账分叉修复）"
            row["task_id"] = tid
            taskstore.append_event(tid, row); n_rows += 1
        taskstore.append_event(tid, {"ev": "migrate-state", "by": "chenxiaojiu/DP(CTO)",
            "task_id": tid, "reason": "按 registry 最新状态重算 §4.1 state（原迁移读的是停更的单文件）",
            "status": last.get("status"), "state": map_state(last.get("status"))})
        n_state += 1
    print(json.dumps({"synced_tasks": n_state, "appended_rows": n_rows}, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    sys.exit(main())
