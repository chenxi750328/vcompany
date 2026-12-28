#!/usr/bin/env python3
"""TSK-DEC-0423=A（总裁 2026-11-22 18:51 裁）：给回执补 created_ts / assigned_ts。

语义（两者不同源，不许一个顶两个）：
  created_ts  = 回执**文件生成**时刻（本次写入时间，UTC+8 秒级）
  assigned_ts = 该任务**被派发**时刻 —— 从台账找 dispatched_at / assigned_at / created_at；
                找不到就写 null 并标 assigned_ts_source="unavailable"（**不编时间**）
旧回执不回改：--only-if-missing（默认）只补缺的字段，已有值不动。

用法：
  python3 tools/receipt-stamp.py data/chenxiaojiu/outbox/TSK-x.json [--dry-run]
"""
import json, os, sys
from datetime import datetime, timedelta, timezone

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.path.join(BASE, "data", "task-registry.jsonl")
TZ = timezone(timedelta(hours=8))
ASSIGN_KEYS = ("dispatched_at", "assigned_at", "assigned_ts", "created_at")


def find_assigned_ts(task_id):
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if e.get("id") == task_id or e.get("task_id") == task_id:
                    for k in ASSIGN_KEYS:
                        if e.get(k):
                            return e[k], f"registry:{k}"
    except FileNotFoundError:
        pass
    return None, "unavailable"


def main():
    ap = _UP()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    changed = 0
    for path in a.paths:
        try:
            d = json.load(open(path, encoding="utf-8"))
        except Exception as e:
            print(f"skip {path}: {e}")
            continue
        before = dict(d)
        if not d.get("created_ts"):
            d["created_ts"] = datetime.now(TZ).isoformat(timespec="seconds")
        if not d.get("assigned_ts"):
            ts, src = find_assigned_ts(d.get("task_id") or "")
            d["assigned_ts"] = ts
            d["assigned_ts_source"] = src
        if d != before:
            changed += 1
            print(f"{'[dry-run] ' if a.dry_run else ''}stamped {path} created_ts={d.get('created_ts')} "
                  f"assigned_ts={d.get('assigned_ts')} src={d.get('assigned_ts_source')}")
            if not a.dry_run:
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False, indent=2)
                os.replace(tmp, path)
        else:
            print(f"skip {path}: 两字段已齐（旧回执不回改）")
    print(f"[receipt-stamp] changed={changed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
