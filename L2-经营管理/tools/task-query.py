#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-query.py — 事务查询（确定性）

职责：
1. 按条件筛选事务（category / status / severity / origin / owner / channel）
2. 输出 JSON 列表
3. --summary 模式：按类别/状态统计

用法：
  # 查所有 DEL 类的 open 事务
  python3 tools/task-query.py --category DEL --status open

  # 查总裁提的 P0 事务
  python3 tools/task-query.py --origin president --severity P0

  # 查某席的责任
  python3 tools/task-query.py --owner chenxiaojiu

  # 统计
  python3 tools/task-query.py --summary

  # 按子类型
  python3 tools/task-query.py --sub_type DEL-REQ
"""

import json
import os
import sys
from datetime import datetime, timezone, timedelta

ROOT = "/home/cx/dptest"
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")
CST = timezone(timedelta(hours=8))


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
    """返回 {id: latest_row}"""
    rows = load_registry()
    latest = {}
    for row in rows:
        rid = row.get("id")
        if rid:
            latest[rid] = row
    return latest


def filter_tasks(latest, category=None, status=None, severity=None, origin=None, owner=None, channel=None, sub_type=None, dedup_key=None):
    """按条件筛选"""
    results = []
    for row in latest.values():
        if category and row.get("category") != category:
            continue
        if status and row.get("status") != status:
            continue
        if severity and row.get("severity") != severity:
            continue
        if origin and row.get("origin") != origin:
            continue
        if owner and row.get("owner_seat") != owner:
            continue
        if channel and row.get("channel") != channel:
            continue
        if sub_type and row.get("sub_type") != sub_type:
            continue
        if dedup_key and row.get("dedup_key") != dedup_key:
            continue
        results.append(row)
    return results


def summary(latest):
    """统计"""
    stats = {
        "total": len(latest),
        "by_category": {},
        "by_status": {},
        "by_severity": {},
        "by_owner": {},
        "open_by_category": {},
    }
    for row in latest.values():
        cat = row.get("category", "UNKNOWN")
        st = row.get("status", "UNKNOWN")
        sev = row.get("severity", "UNSET")
        own = row.get("owner_seat", "UNASSIGNED")

        stats["by_category"][cat] = stats["by_category"].get(cat, 0) + 1
        stats["by_status"][st] = stats["by_status"].get(st, 0) + 1
        stats["by_severity"][sev] = stats["by_severity"].get(sev, 0) + 1
        stats["by_owner"][own] = stats["by_owner"].get(own, 0) + 1

        if st in ("open", "pending", "in_progress", "blocked"):
            stats["open_by_category"][cat] = stats["open_by_category"].get(cat, 0) + 1

    return stats


def main():
    import argparse
    p = argparse.ArgumentParser(description="事务查询")
    p.add_argument("--category", choices=["DEL", "GRV", "DEC"])
    p.add_argument("--status")
    p.add_argument("--severity", choices=["P0", "P1", "P2", "P3"])
    p.add_argument("--origin", choices=["president", "customer", "market", "project"])
    p.add_argument("--owner")
    p.add_argument("--channel")
    p.add_argument("--sub_type")
    p.add_argument("--dedup_key")
    p.add_argument("--summary", action="store_true", help="统计模式")
    p.add_argument("--id", help="按 id 查单条")
    p.add_argument("--limit", type=int, default=100, help="最多返回条数")
    args = p.parse_args()

    if args.id:
        # 查单条（含历史）。current = 台账**最后一行**，也就是真状态。
        # 2026-11-24 加 current：--id 原来只回 results（全部历史行），一单几十行时
        # 人和脚本都得自己"取最后一条"才算对 —— 0505 实测回 15 行、真状态在第 15 行。
        # 注意不能按 updated_ts 排序取最新：同一秒可能写多行（0505 20:19:55 三行），
        # 时间戳分不出先后；只有文件行序是权威（append-only）。
        rows = load_registry()
        matched = [r for r in rows if r.get("id") == args.id]
        out = {"success": True, "count": len(matched), "results": matched}
        if matched:
            out["current"] = matched[-1]
            out["current_from"] = "last-line-wins（不按 updated_ts 排，同秒多行时时间戳无区分力）"
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return

    if args.summary:
        latest = get_latest_by_id()
        print(json.dumps({"success": True, "summary": summary(latest)}, ensure_ascii=False, indent=2))
        return

    latest = get_latest_by_id()
    results = filter_tasks(
        latest,
        category=args.category,
        status=args.status,
        severity=args.severity,
        origin=args.origin,
        owner=args.owner,
        channel=args.channel,
        sub_type=args.sub_type,
        dedup_key=args.dedup_key,
    )

    # 排序：severity P0 > P1 > P2 > P3，然后 updated_ts 降序
    sev_order = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
    results.sort(key=lambda r: (
        sev_order.get(r.get("severity", "P3"), 9),
        r.get("updated_ts", ""),
    ), reverse=False)
    # severity 升序（P0 在前），ts 降序（新在前）
    results.sort(key=lambda r: sev_order.get(r.get("severity", "P3"), 9))
    results.sort(key=lambda r: r.get("updated_ts", ""), reverse=True)

    results = results[:args.limit]
    print(json.dumps({"success": True, "count": len(results), "results": results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
