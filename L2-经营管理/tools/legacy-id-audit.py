#!/usr/bin/env python3
"""legacy-id-audit.py — 一条命令复算「非规范 id 且未标记」数（TSK-DEL-0450）

真源：data/task-registry.jsonl（每 id 最后一行生效）。
判据：id 含 [A-Za-z0-9._-] 之外字符 = 非规范；legacy_nonstandard_id=true 或
id_legacy_malformed=true = 已标记（2026-11-22 旧标算已标记）。

用法：
  python3 tools/legacy-id-audit.py               # 文本
  python3 tools/legacy-id-audit.py --json        # 机读
  python3 tools/legacy-id-audit.py --strict      # 有未标记项 rc=1（验收/CI 用）
  python3 tools/legacy-id-audit.py --registry /tmp/task-registry.jsonl
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from taskid_rules import is_nonstandard, is_marked  # noqa: E402

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = "/home/cx/dptest"


def load_latest(path: str) -> dict:
    latest = {}
    if not os.path.exists(path):
        return latest
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            tid = row.get("id") or row.get("task_id")
            if tid:
                latest[str(tid)] = row
    return latest


def main() -> int:
    ap = _UP()
    ap.add_argument("--registry", default=os.path.join(ROOT, "data", "task-registry.jsonl"))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="有未标记项时 rc=1")
    a = ap.parse_args()

    latest = load_latest(a.registry)
    nonstandard, marked, unmarked, lacking_exact = [], [], [], []
    for tid, row in latest.items():
        if not is_nonstandard(tid):
            continue
        nonstandard.append(tid)
        if is_marked(row):
            marked.append({"id": tid, "status": row.get("status"),
                           "marker": "legacy_nonstandard_id" if row.get("legacy_nonstandard_id") else "id_legacy_malformed"})
        else:
            unmarked.append({"id": tid, "status": row.get("status")})
        if row.get("legacy_nonstandard_id") is not True:
            lacking_exact.append({"id": tid, "status": row.get("status"),
                                  "old_marker": bool(row.get("id_legacy_malformed"))})

    result = {
        "registry": a.registry,
        "nonstandard_total": len(nonstandard),
        "marked_total": len(marked),
        "unmarked_total": len(unmarked),
        "missing_exact_field_total": len(lacking_exact),
        "unmarked": unmarked,
        "marked": marked,
        "missing_exact_field": lacking_exact,
        "ok": not unmarked,
    }
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        print("非规范 id 且未标记: %d" % len(unmarked))
        print("非规范 id 已标记（含 2026-11-22 旧标）: %d" % len(marked))
        print("非规范 id 缺 legacy_nonstandard_id: %d" % len(lacking_exact))
        print("非规范 id 总数: %d" % len(nonstandard))
        for row in unmarked:
            print("  ✗ %s (status=%s)" % (row["id"], row["status"]))
    return 0 if (not unmarked or not a.strict) else 1


if __name__ == "__main__":
    sys.exit(main())
