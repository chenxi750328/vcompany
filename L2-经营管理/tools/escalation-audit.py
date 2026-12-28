#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0451：一条命令分别复算「因任务已终结而 skip」与「被升级」。

被升级口径：reports/president-pending-queue.jsonl 中 category=WAKE_ESCALATION 的行
（小脑升级唯一入口）。skip 口径：reports/escalation-skipped.jsonl 的 append-only 行。
"""
from __future__ import annotations

import json
import os
from collections import Counter

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = "/home/cx/dptest"
SKIP = os.environ.get("CER_ESCALATION_SKIP") or os.path.join(ROOT, "reports", "escalation-skipped.jsonl")
QUEUE = os.environ.get("CER_PRESIDENT_QUEUE") or os.path.join(ROOT, "reports", "president-pending-queue.jsonl")


def lines(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except Exception:
                    continue
    except FileNotFoundError:
        pass
    return out


def main():
    ap = _UP(description="复算小脑升级链：skip / 上台分开计数")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    skips = lines(SKIP)
    queue = lines(QUEUE)
    escalated = [r for r in queue if str(r.get("category") or "") == "WAKE_ESCALATION"]
    terminal = [r for r in skips if r.get("reason") == "task_terminal"]
    bug = [r for r in skips if r.get("action") == "bug" or r.get("reason") == "bug_not_ruling"]
    other = [r for r in skips if r not in terminal and r not in bug]
    per = Counter(str(r.get("task_id") or "?") for r in terminal)

    result = {
        "escalated_total": len(escalated),
        "skipped_total": len(skips),
        "skipped_terminal_total": len(terminal),
        "skipped_bug_total": len(bug),
        "skipped_other_total": len(other),
        "terminal_by_task": dict(per),
        "latest_escalated": [r.get("doc") or r.get("target") for r in escalated[-5:]],
        "latest_terminal_skip": [r.get("task_id") for r in terminal[-5:]],
        "sources": {"escalated": QUEUE, "skipped": SKIP},
    }
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("被升级上台: %d" % result["escalated_total"])
        print("因任务已终结 skip: %d" % result["skipped_terminal_total"])
        print("因 bug 分流 skip: %d" % result["skipped_bug_total"])
        print("其他 skip: %d" % result["skipped_other_total"])
        print("明细: %s" % json.dumps(result["terminal_by_task"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
