#!/usr/bin/env python3
"""task-backfill-export.py — 把 reports/task-backfill-queue.jsonl 按「字段缺口 + owner」导出成批

给 VP 的 backfill 排队用（M 行：VP 认领队列）。只读，不改台账。

用法：
  python3 tools/task-backfill-export.py --summary                 # 缺口分布总览
  python3 tools/task-backfill-export.py --batch 1 --size 10       # 第 1 批 10 条清单
  python3 tools/task-backfill-export.py --by-owner                # 按 owner 分组（VP 明早按批做的入口）
  python3 tools/task-backfill-export.py --csv /tmp/batch1.csv     # 导出 CSV
"""
import argparse, collections, csv, json, os, sys

ROOT = "/home/cx/dptest"
QUEUE = os.path.join(ROOT, "reports", "task-backfill-queue.jsonl")
SPEC_FIELDS = ("acceptance_criteria", "owner_seat", "dedup_key")


def load():
    rows, seen = [], set()
    if not os.path.exists(QUEUE):
        return rows
    for line in open(QUEUE, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        tid = r.get("task_id")
        if tid and tid not in seen:      # 队列可能被重复追加，按 task_id 去重
            seen.add(tid)
            rows.append(r)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--batch", type=int)
    ap.add_argument("--size", type=int, default=10)
    ap.add_argument("--by-owner", action="store_true")
    ap.add_argument("--csv")
    ap.add_argument("--rebuild-queue", action="store_true",
                    help="按当前台账重建队列（去重、补全）：非终态且缺 §3.2 任一必填")
    a = ap.parse_args()

    if a.rebuild_queue:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import taskstore
        allrows = taskstore.latest_all() or {}
        TERMINAL = {"closed", "canceled", "cancelled"}
        out_rows, seen = [], set()
        for tid, r in sorted(allrows.items()):
            st = str(r.get("status") or "").strip().lower()
            if st in TERMINAL or tid in seen:
                continue
            miss = [k for k in SPEC_FIELDS if not str(r.get(k) or "").strip()]
            if not miss:
                continue
            seen.add(tid)
            out_rows.append({"task_id": tid, "state": r.get("state"), "status": r.get("status"),
                             "missing": miss, "owner": r.get("owner_seat"),
                             "title": str(r.get("title") or "")[:60],
                             "queued_at": r.get("ts"), "claim": None, "rebuilt": True})
        with open(QUEUE, "w", encoding="utf-8") as f:
            for r in out_rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(json.dumps({"rebuilt": True, "rows": len(out_rows),
                          "queue": os.path.relpath(QUEUE, ROOT)}, ensure_ascii=False))
        return 0

    rows = load()
    if not rows:
        print(json.dumps({"queue": QUEUE, "rows": 0}))
        return 1

    gap = collections.Counter()
    for r in rows:
        for m in r.get("missing") or []:
            gap[m] += 1
    out = {"queue_file": os.path.relpath(QUEUE, ROOT), "unique_tasks": len(rows),
           "missing_field_distribution": dict(gap.most_common()),
           "by_state": dict(collections.Counter(r.get("state") for r in rows).most_common()),
           "by_owner": dict(collections.Counter(str(r.get("owner") or "(空)") for r in rows).most_common())}

    if a.summary or not (a.batch or a.by_owner or a.csv):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0

    if a.by_owner:
        groups = collections.defaultdict(list)
        for r in rows:
            groups[str(r.get("owner") or "(空)")].append(r)
        print(json.dumps({k: {"count": len(v), "ids": [x["task_id"] for x in v]}
                          for k, v in sorted(groups.items(), key=lambda kv: -len(kv[1]))},
                         ensure_ascii=False, indent=1))
        return 0

    if a.batch:
        start = (a.batch - 1) * a.size
        sel = rows[start:start + a.size]
        print(json.dumps({"batch": a.batch, "size": a.size, "range": [start, start + len(sel)],
                          "total": len(rows),
                          "tasks": [{"task_id": r["task_id"], "state": r.get("state"),
                                     "status": r.get("status"), "missing": r.get("missing"),
                                     "owner": r.get("owner"), "title": r.get("title")} for r in sel]},
                         ensure_ascii=False, indent=1))
        return 0

    if a.csv:
        with open(a.csv, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["task_id", "state", "status", "missing", "owner", "title"])
            for r in rows:
                w.writerow([r["task_id"], r.get("state"), r.get("status"),
                            "|".join(r.get("missing") or []), r.get("owner"), r.get("title")])
        print(json.dumps({"csv": a.csv, "rows": len(rows)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
