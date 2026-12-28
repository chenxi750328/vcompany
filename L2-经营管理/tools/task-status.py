#!/usr/bin/env python3
"""task-status.py — 状态分类的唯一读取入口（真源 config/task-status-classes.json）。

为什么有这个工具：
  台账里有 19 个 status，但「哪些算活跃」从来没定义过。
  于是 CTO 算 8、VP 算 14、按真源算 29 —— 同一件事实三个答案。
  本工具把分类收成一处，任何统计口径必须经它，不许各自拍。

用法：
  python3 tools/task-status.py                    # 各类状态分布
  python3 tools/task-status.py --class active      # 列出活跃单
  python3 tools/task-status.py --of TSK-DEL-REQ-REQ-009
  python3 tools/task-status.py --check             # 台账里出现未分类状态则退非零
"""
from __future__ import annotations

import argparse
import collections
import json
import sys

CFG = "/home/cx/dptest/config/task-status-classes.json"
REGISTRY = "/home/cx/dptest/data/task-registry.jsonl"


def classes() -> dict:
    d = json.load(open(CFG, encoding="utf-8"))
    out = {}
    for name, body in d["classes"].items():
        for s in body["statuses"]:
            out[s] = name
    return out


def load() -> dict:
    rows = {}
    with open(REGISTRY, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("id"):
                rows[r["id"]] = r
    return rows


def classify(status) -> str:
    m = classes()
    return m.get(str(status), "unknown")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--class", dest="cls", help="active|waiting|terminal")
    ap.add_argument("--of", help="查某张单的分类")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    rows = load()
    if a.of:
        r = rows.get(a.of) or {}
        print(json.dumps({"id": a.of, "status": r.get("status"), "class": classify(r.get("status"))},
                         ensure_ascii=False))
        return 0
    dist = collections.Counter(classify(r.get("status")) for r in rows.values())
    if a.cls:
        hit = [r for r in rows.values() if classify(r.get("status")) == a.cls]
        print(f"{a.cls} {len(hit)} 张")
        for r in hit:
            print(f"  {r['id']:30s} {str(r.get('status')):20s} {str(r.get('owner_seat'))[:26]}")
        return 0
    print(f"唯一任务 {len(rows)} ｜ 分类口径：{CFG}")
    for k, v in dist.most_common():
        print(f"  {k:10s} {v}")
    if a.check:
        bad = {str(r.get('status')) for r in rows.values() if classify(r.get("status")) == "unknown"}
        if bad:
            print(f"\n❌ 未分类状态：{sorted(bad)} —— 请先在真源里定义，不许默认归类", file=sys.stderr)
            return 1
        print("\n✅ 全部状态均已分类")
    return 0


if __name__ == "__main__":
    sys.exit(main())
