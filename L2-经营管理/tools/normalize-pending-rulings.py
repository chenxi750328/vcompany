#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""normalize-pending-rulings.py — pending-rulings.json status 枚举化（审计意见书 §6 V9）。

判据: V9【中,VP】status 塞长文本机器不可聚合（246 条里实待裁仅 5 条「待总裁裁决」，
其余混「已合并去重…/已落格…/已拍板…」长文本）。

规则:
  - status 不在 ENUM ⇒ status_text=原文（保留，兼容既有子串/正则消费者）, status=映射枚举
  - status 已在 ENUM ⇒ 原样（幂等，重跑零变化）
  - ENUM: pending_president / pending_review / ruled / landed / merged / resolved / partial / other
  - 只改 status 与新增 status_text 两项，其它字段一律不动
  - 写入端 auto-president-todo.py 已同步改为写 pending_president + status_text（防复发）

纪律: 备份 + 原子写；flock(reviews-site/data/.pending-rulings.lock)。
用法: python3 tools/normalize-pending-rulings.py [--dry-run]
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

# TSK-DEL-0370 strict args + PB-006：--help exit 0 零写；写操作默认 dry-run、--apply 落盘（统一入口 _cli）
import _cli
_CLI_ALLOWED = ('--dry-run',)
_cli.parse_args(prog="tools/normalize-pending-rulings.py",
                description="pending-rulings.json 状态归一（默认 dry-run，--apply 落盘；--dry-run 兼容保留）",
                allowed=_CLI_ALLOWED, writes=True)

F = Path("/home/cx/dptest/reviews-site/data/pending-rulings.json")
LOCK = F.parent / ".pending-rulings.lock"
ENUM = {"pending_president", "pending_review", "ruled", "landed",
        "merged", "resolved", "partial", "other"}


def map_status(s: str) -> str:
    t = str(s).strip()
    if t in ENUM:
        return t
    if "待总裁裁决" in t:
        return "pending_president"
    if "待独立复核" in t:
        return "pending_review"
    if "已解决" in t:
        return "resolved"
    if "部分完成" in t:
        return "partial"
    if t.startswith("已合并去重"):
        return "merged"
    if "已落格" in t:
        return "landed"
    if "已拍板" in t or "已裁" in t or t.startswith("CCB"):
        return "ruled"
    return "other"


def main() -> int:
    dry = "--dry-run" in sys.argv or "--apply" not in sys.argv   # PB-006：默认 dry-run，--apply 才落盘
    d = json.loads(F.read_text(encoding="utf-8"))
    # TSK-DEL-0370：新结构 president_items/incomplete_items/archived_items（兼容旧 items）
    if isinstance(d, dict) and not isinstance(d.get("items"), list):
        _lists = [(k, d[k]) for k in ("president_items", "incomplete_items", "archived_items")
                  if isinstance(d.get(k), list)]
        if not _lists:
            print("FAIL: pending-rulings.json 结构异常（无 items/president_items 列表）")
            return 2
        lists = _lists
    elif isinstance(d, dict):
        lists = [("items", d["items"])]
    else:
        lists = [("items", d)]
    items = [it for _, lst in lists for it in lst if isinstance(it, dict)]
    total_before = len(items)
    changed = 0
    before = Counter(str(it.get("status") or "")[:14] for it in items)
    for it in items:
        st = str(it.get("status") or "").strip()
        if st in ENUM:
            continue
        it["status_text"] = st
        it["status"] = map_status(st)
        changed += 1
    if not dry and changed:
        ts = datetime.now().strftime("%Y%m%dT%H%M%S")
        (F.parent / f"pending-rulings.backup-{ts}.json").write_text(
            F.read_text(encoding="utf-8"), encoding="utf-8")
        LOCK.touch()
        with open(LOCK, "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            tmp = str(F) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(tmp, F)
    total_after = len(items)
    if total_after != total_before:   # TSK-DEL-0370：守恒（normalize 不得增删卡）
        print(f"FAIL: 卡数变化 {total_before}→{total_after}，拒绝写入")
        return 3
    after = Counter(str(it.get("status") or "") for it in items)
    print(json.dumps({
        "changed": changed,
        "items": len(items),
        "by_list": {k: len(v) for k, v in lists},
        "dry_run": dry,
        "status_dist_before": dict(before),
        "status_dist_after": dict(after),
        "pending_president_now": sum(1 for it in items if it.get("status") == "pending_president"),
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
