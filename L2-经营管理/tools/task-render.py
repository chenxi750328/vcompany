#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-render.py — 事务渲染（确定性）

职责：
1. 读 task-registry.jsonl（真源）
2. 渲染为 task-board.json（总裁工作台用）
3. 3 TAB：DEL / GRV / DEC
4. 每个 TAB 内：筛选 + 排序 + 状态分布

输出：reviews-site/data/task-board.json

用法：
  python3 tools/task-render.py
  python3 tools/task-render.py --output /path/to/task-board.json
"""

import json
import os
import sys
from datetime import datetime, timezone, timedelta

ROOT = "/home/cx/dptest"
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
OUTPUT = os.path.join(ROOT, "reviews-site", "data", "task-board.json")
CST = timezone(timedelta(hours=8))


def now_iso():
    return datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def load_registry():
    if not os.path.exists(REGISTRY):
        return []
    lines = []
    with open(REGISTRY, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                lines.append(json.loads(line))
    return lines


def get_latest_by_id():
    rows = load_registry()
    latest = {}
    for row in rows:
        rid = row.get("id")
        if rid:
            latest[rid] = row
    return latest


def render_tab(rows, category):
    """渲染一个 TAB"""
    # 按子类型分组
    by_sub_type = {}
    for row in rows:
        st = row.get("sub_type", "UNKNOWN")
        by_sub_type.setdefault(st, []).append(row)

    # 状态分布
    status_dist = {}
    for row in rows:
        s = row.get("status", "unknown")
        status_dist[s] = status_dist.get(s, 0) + 1

    # 排序：open/pending > in_progress > blocked > verified/ruled > closed
    status_order = {
        "open": 0, "pending": 0,
        "in_progress": 1,
        "blocked": 2,
        "verified": 3, "ruled": 3,
        "executed": 4,
        "closed": 5,
    }

    sorted_rows = sorted(rows, key=lambda r: (
        status_order.get(r.get("status", ""), 99),
        r.get("updated_ts", ""),
    ))

    # 简化输出（给前端用）
    simplified = []
    for row in sorted_rows:
        simplified.append({
            "id": row.get("id"),
            "title": row.get("title"),
            "sub_type": row.get("sub_type"),
            "origin": row.get("origin"),
            "channel": row.get("channel"),
            "status": row.get("status"),
            "severity": row.get("severity", ""),
            "owner_seat": row.get("owner_seat"),
            "acceptance_criteria": row.get("acceptance_criteria", ""),
            "created_ts": row.get("created_ts"),
            "updated_ts": row.get("updated_ts"),
            "ref": row.get("ref", ""),
            # TSK-DEL-0450：非规范存量 id 的 grandfather 标记必须随看板输出，
            # 否则工作台只看到原 id，无法区分「已标记/未标记」。
            "legacy_nonstandard_id": bool(row.get("legacy_nonstandard_id")),
            "legacy_id": row.get("legacy_id", ""),
        })

    return {
        "category": category,
        "total": len(rows),
        "status_distribution": status_dist,
        "by_sub_type": {k: len(v) for k, v in by_sub_type.items()},
        "items": simplified,
    }


def main():
    import argparse
    p = argparse.ArgumentParser(description="事务渲染")
    p.add_argument("--output", default=OUTPUT, help="输出文件路径")
    args = p.parse_args()

    latest = get_latest_by_id()
    all_rows = list(latest.values())

    # 3 TAB
    del_rows = [r for r in all_rows if r.get("category") == "DEL"]
    grv_rows = [r for r in all_rows if r.get("category") == "GRV"]
    dec_rows = [r for r in all_rows if r.get("category") == "DEC"]

    board = {
        "generated_ts": now_iso(),
        "total": len(all_rows),
        "tabs": {
            "DEL": render_tab(del_rows, "DEL"),
            "GRV": render_tab(grv_rows, "GRV"),
            "DEC": render_tab(dec_rows, "DEC"),
        },
        "summary": {
            "open_total": sum(1 for r in all_rows if r.get("status") in ("open", "pending", "in_progress", "blocked")),
            "closed_total": sum(1 for r in all_rows if r.get("status") == "closed"),
            "p0_open": sum(1 for r in all_rows if r.get("severity") == "P0" and r.get("status") != "closed"),
        },
    }

    os.makedirs(os.path.dirname(args.output), exist_ok=True)
    # 2026-11-22（DP）：原子写。加 timer 后每 10 分钟重渲染，而 serve.py 每次请求现读该文件，
    # 直接 "w" 覆盖有「读到半截 JSON」窗口（浏览器侧表现为看板报错）。
    tmp = args.output + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(board, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, args.output)

    # 2026-11-01 修复：不再覆盖 pending-rulings.json（该文件由 auto-president-todo.py 管理）

    print(json.dumps({
        "success": True,
        "output": args.output,
        "total": len(all_rows),
        "open": board["summary"]["open_total"],
        "closed": board["summary"]["closed_total"],
        "p0_open": board["summary"]["p0_open"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
