#!/usr/bin/env python3
"""backfill-queue-resolve.py — 把 backfill 队列「解析」成事实：队列只存 id + 缺口，其余字段一律现场取

为什么（2026-11-22 09:3x VP 抓到）：`reports/task-backfill-queue.jsonl` 建的时候没带 title，
三小时后我把它当"任务没标题"读了 ⇒ 差点按 133 条误关真单。
根因不是谁的记性问题，是**派生件（队列）被当成事实源读**（今晚第 7 个变体）。

所以本工具是队列的唯一读法：
  · 队列行只提供 task_id / missing / queued_at（身份与缺口）
  · title / status / state / owner / acceptance / dedup_key **全部从 registry（权威）现取**
  · 输出带 registry 行号，便于回原文核对
  · 若队列行里带了 title 等事实字段，本工具**忽略并告警**（防止再被快照骗一次）

用法：
  python3 tools/backfill-queue-resolve.py                      # 概况
  python3 tools/backfill-queue-resolve.py --batch 1 --size 10   # 第 1 批（1-based）
  python3 tools/backfill-queue-resolve.py --json reports/x.json
"""
import json
import os
import sys

sys.path.insert(0, "/home/cx/dptest/tools")
import taskstore  # noqa: E402

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = "/home/cx/dptest"
QUEUE = os.path.join(ROOT, "reports", "task-backfill-queue.jsonl")
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")
DONE = os.path.join(ROOT, "data", "task-backfill-done.jsonl")

FACT_FIELDS = ("title", "status", "state", "owner", "owner_seat", "acceptance_criteria", "dedup_key")
IDENTITY_FIELDS = ("task_id", "missing", "queued_at", "rebuilt", "claim")


def load_registry():
    reg = {}
    for lineno, line in enumerate(open(REGISTRY, encoding="utf-8"), 1):
        line = line.strip()
        if not line:
            continue
        d = json.loads(line)
        i = d.get("id") or d.get("task_id")
        if i:
            reg[i] = (lineno, d)      # 最后一行生效
    return reg


def main():
    ap = _UP()
    ap.add_argument("--batch", type=int, default=0, help="第几批（1-based，0=不出批）")
    ap.add_argument("--size", type=int, default=10)
    ap.add_argument("--json", default="")
    ap.add_argument("--include-done", action="store_true")
    ap.add_argument("--stale-ok", action="store_true",
                    help="按队列快照的 missing 出批（默认**不**这么做：快照会过期且过期方式是"
                         "『多报缺口』，按它补会给已补过的再补一遍）")
    ap.add_argument("--live-only", action="store_true", help="（默认行为，保留兼容）")
    a = ap.parse_args()

    q = [json.loads(l) for l in open(QUEUE, encoding="utf-8") if l.strip()]
    reg = load_registry()
    view = taskstore.latest_all() or {}
    done = set()
    if os.path.exists(DONE):
        for l in open(DONE, encoding="utf-8"):
            l = l.strip()
            if l:
                done.add(json.loads(l).get("task_id"))

    warned = [r.get("task_id") for r in q if any(f in r for f in FACT_FIELDS)]
    rows = []
    for r in q:
        tid = r.get("task_id")
        if not tid:
            continue
        if not a.include_done and tid in done:
            continue
        ln, src = reg.get(tid, (None, {}))
        cur = view.get(tid) or {}

        def _has(f):
            return bool(str(src.get(f) or cur.get(f) or "").strip())

        live_missing = [f for f in ("acceptance_criteria", "owner_seat", "dedup_key") if not _has(f)]
        if not a.stale_ok and not live_missing:
            continue
        rows.append({
            "live_missing": live_missing,
            "task_id": tid,
            "registry_line": ln,
            "missing": r.get("missing") or [],
            "queued_at": r.get("queued_at"),
            "title": (src.get("title") or cur.get("title") or ""),
            "status": src.get("status") or cur.get("status"),
            "state": src.get("state") or cur.get("state"),
            "owner": src.get("owner_seat") or cur.get("owner_seat"),
            "category": src.get("category") or cur.get("category"),
            "has_acceptance": bool(str(src.get("acceptance_criteria") or cur.get("acceptance_criteria") or "").strip()),
            "dedup_key": src.get("dedup_key") or cur.get("dedup_key"),
            "title_source": "registry L%d" % ln if ln else "MISSING_IN_REGISTRY",
        })

    out = {
        "queue_rows": len(q), "pending": len(rows), "done": len(done),
        "titles_empty_in_registry": [r["task_id"] for r in rows if not r["title"].strip()],
        "rows_with_fact_fields_in_queue": len(warned),
        "note": "队列只提供 id+missing；其余字段本工具从 registry 现取（派生件不复制事实源字段）",
    }
    out["live_missing_counts"] = {
        f: sum(1 for r in rows if f in (r.get("live_missing") or []))
        for f in ("acceptance_criteria", "owner_seat", "dedup_key")}
    out["queue_stale"] = len(q) - len(rows) if a.live_only else None
    if a.batch:
        start = (a.batch - 1) * a.size
        out["batch"] = a.batch
        out["size"] = a.size
        out["items"] = rows[start:start + a.size]
    else:
        out["sample"] = rows[:3]
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if a.json:
        json.dump(out, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
