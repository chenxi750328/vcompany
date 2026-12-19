#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dec-rerule-count.py — 复算「DEC ruled 但无裁决凭据」的卡数（只读）

TSK-DEL-0448 验收 #5：一条命令复算，随重裁推进递减。
凭据口径（任一即算有据）：
  1) 最新行 ruling.decision ∈ {A,B,C,驳回} 且 ruling.by 非空；
  2) reviews-site/data/ruling-signs.jsonl 有同 id、choice 非空的签名行。
默认只统计规范 id（TSK-DEC-nnnn / TSK-DEC-RUL-n-nnnnnn）；--all 连非规范 id 一起列。
"""
import json, os, re, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.path.join(BASE, "data", "task-registry.jsonl")
SIGNS = os.path.join(BASE, "reviews-site", "data", "ruling-signs.jsonl")
CANON = re.compile(r"^TSK-DEC-(RUL-\d+-\d+|\d{4})$")
DECISIONS = {"A", "B", "C", "驳回"}


def add(items, path):
    if not os.path.isfile(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            items.append(json.loads(line))
        except Exception:
            continue


def main():
    ap = _UP()
    ap.add_argument("--registry", default=os.environ.get("TASK_REGISTRY", REGISTRY))
    ap.add_argument("--signs", default=SIGNS)
    ap.add_argument("--all", action="store_true", help="连非规范 id 也统计")
    ap.add_argument("--list", action="store_true", help="列出 id")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    rows = []
    add(rows, args.registry)
    latest = {}
    for r in rows:
        if r.get("id"):
            latest[r["id"]] = r
    signs = {}
    srows = []
    add(srows, args.signs)
    for s in srows:
        if s.get("id") and str(s.get("choice") or "").strip():
            signs[str(s["id"])] = True

    canon, noncanon = [], []
    for i, r in latest.items():
        if str(r.get("category")) != "DEC" or r.get("status") != "ruled":
            continue
        rl = r.get("ruling") or {}
        has = (rl.get("decision") in DECISIONS and str(rl.get("by") or "").strip()) or signs.get(i)
        if has:
            continue
        (canon if CANON.match(i) else noncanon).append(i)

    out = {"canonical_count": len(canon), "canonical_ids": sorted(canon),
           "noncanonical_count": len(noncanon), "noncanonical_ids": sorted(noncanon)}
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("ruled DEC 无裁决凭据: %d（规范 id）" % len(canon))
        if args.list:
            for i in sorted(canon):
                print("  " + i)
        print("非规范 id（隔离，不计入）: %d" % len(noncanon))
        if args.list:
            for i in sorted(noncanon):
                print("  " + i)
    if args.all:
        return 0 if not canon and not noncanon else 1
    return 0 if not canon else 1


if __name__ == "__main__":
    sys.exit(main())
