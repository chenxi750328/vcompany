#!/usr/bin/env python3
"""⚠️ DANGEROUS / 已废（2026-11-19 TSK-DEL-0370 处置，VP 批准）
原位置 tools/migrate-to-registry.py；一次性脚本/无调用方/写死历史快照或直接改产物。
保留仅为历史取证。默认拒绝执行：必须 ALLOW_ONEOFF_OVERWRITE=1 且带 --apply 才写。
"""
import os as _os, sys as _sys
if _os.environ.get("ALLOW_ONEOFF_OVERWRITE") != "1" or "--apply" not in _sys.argv:
    print("REFUSED: 一次性脚本默认不执行（ALLOW_ONEOFF_OVERWRITE=1 + --apply 才写）", file=_sys.stderr)
    _sys.exit(2)

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""migrate-to-registry.py — 现有数据迁移到 task-registry.jsonl

职责：
1. 读各数据源
2. 映射到新 schema
3. 调 task-register.py 写入（带 dedup）
4. 输出迁移报告

数据源：
- reviews-site/data/pending-rulings.json (117) → DEC
- reviews-site/data/problem-tickets.json (6) → DEL-WO / GRV
- /home/cx/smartag/data/wo-registry.jsonl (94) → DEL-WO
- reviews-site/data/requirement-board.json (ORs) → DEL-REQ

原则：
- 旧信息不丢失（保留原始字段到 ref/note）
- 少的信息补充（origin/channel/severity 推断）
- 已迁移的不重复（dedup_key 防重）
"""

import json
import os
import subprocess
import sys

ROOT = "/home/cx/dptest"
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")
REGISTER = os.path.join(ROOT, "tools", "task-register.py")

# 状态映射（旧 → 新）
STATUS_MAP = {
    # pending-rulings
    "pending_president": "pending",
    # problem-tickets
    "new": "open",
    "dispatched": "in_progress",
    "testing": "in_progress",
    "closed": "closed",
    # wo-registry
    "open": "open",
    "in_progress": "in_progress",
    "done": "closed",
    "completed": "closed",
    # requirement-board
    "proposed": "open",
    "accepted": "open",
    "in_progress": "in_progress",
    "delivered": "closed",
    "rejected": "closed",
    "canceled": "closed",
    "canceled-test": "closed",
}

# severity 映射
SEV_MAP = {
    "高": "P1",
    "中": "P2",
    "低": "P3",
    "P0": "P0",
    "P1": "P1",
    "P2": "P2",
    "P3": "P3",
    "normal": "P2",
    "high": "P1",
    "critical": "P0",
}


def now_iso():
    from datetime import datetime, timezone, timedelta
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def register(task_json):
    """调 task-register.py 写入"""
    payload = json.dumps(task_json, ensure_ascii=False)
    r = subprocess.run(
        ["python3", REGISTER, "--json", payload],
        capture_output=True, text=True, timeout=10
    )
    if r.returncode == 0:
        try:
            result = json.loads(r.stdout)
            return result
        except:
            return {"success": True, "raw": r.stdout}
    else:
        try:
            result = json.loads(r.stdout)
            return result
        except:
            return {"success": False, "error": r.stderr or r.stdout}


def check_dedup(dedup_key):
    """检查是否已存在"""
    if not os.path.exists(REGISTRY):
        return False
    with open(REGISTRY, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                d = json.loads(line)
                if d.get("dedup_key") == dedup_key:
                    return True
    return False


def migrate_pending_rulings():
    """pending-rulings.json → DEC"""
    path = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")
    if not os.path.exists(path):
        return {"source": "pending-rulings", "migrated": 0, "skipped": 0}

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    items = data.get("items", data if isinstance(data, list) else [])
    migrated = 0
    skipped = 0
    errors = []

    for item in items:
        dedup_key = item.get("id", "") or f"rul-{item.get('title','')[:30]}"
        
        if check_dedup(dedup_key):
            skipped += 1
            continue

        task = {
            "category": "DEC",
            "sub_type": "DEC-RULING",
            "origin": "president" if "总裁" in item.get("owner", "") else "project",
            "channel": "audit" if "audit" in str(item.get("note", "")) else "conversation",
            "title": item.get("title", "")[:100],
            "status": STATUS_MAP.get(item.get("status", "pending"), "pending"),
            "owner_seat": "chenxiaojiu",
            "severity": SEV_MAP.get(item.get("severity", ""), "P2"),
            "dedup_key": dedup_key,
            "ref": f"pending-rulings.json#{item.get('id','')}",
            "acceptance_criteria": "总裁裁决",
            "note": item.get("note", "")[:500],
            "action": item.get("action", ""),
        }

        result = register(task)
        if result.get("success"):
            migrated += 1
        else:
            if "already exists" in str(result.get("error", "")):
                skipped += 1
            else:
                errors.append(f"{dedup_key}: {result.get('error','')}")

    return {"source": "pending-rulings", "migrated": migrated, "skipped": skipped, "errors": errors[:5]}


def migrate_problem_tickets():
    """problem-tickets.json → DEL-WO"""
    path = os.path.join(ROOT, "reviews-site", "data", "problem-tickets.json")
    if not os.path.exists(path):
        return {"source": "problem-tickets", "migrated": 0, "skipped": 0}

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    items = data if isinstance(data, list) else data.get("tickets", data.get("items", []))
    migrated = 0
    skipped = 0
    errors = []

    for item in items:
        dedup_key = item.get("id", "")
        
        if check_dedup(dedup_key):
            skipped += 1
            continue

        # 判断是 DEL 还是 GRV
        title = item.get("title", "")
        if any(k in title for k in ["缺陷", "BUG", "bug", "接口", "CORS", "并发"]):
            cat, sub = "DEL", "DEL-WO"
        else:
            cat, sub = "GRV", "GRV-MECH"

        task = {
            "category": cat,
            "sub_type": sub,
            "origin": "project",
            "channel": "audit",
            "title": title[:100],
            "status": STATUS_MAP.get(item.get("status", "open"), "open"),
            "owner_seat": item.get("owner", "chenxiaojiu"),
            "severity": SEV_MAP.get(item.get("severity", ""), "P2"),
            "dedup_key": dedup_key,
            "ref": f"problem-tickets.json#{dedup_key}",
            "acceptance_criteria": item.get("acceptance", "修复并验证"),
            "note": item.get("desc", item.get("note", ""))[:500],
        }

        result = register(task)
        if result.get("success"):
            migrated += 1
        else:
            if "already exists" in str(result.get("error", "")):
                skipped += 1
            else:
                errors.append(f"{dedup_key}: {result.get('error','')}")

    return {"source": "problem-tickets", "migrated": migrated, "skipped": skipped, "errors": errors[:5]}


def migrate_wo_registry():
    """wo-registry.jsonl → DEL-WO"""
    path = "/home/cx/smartag/data/wo-registry.jsonl"
    if not os.path.exists(path):
        return {"source": "wo-registry", "migrated": 0, "skipped": 0}

    migrated = 0
    skipped = 0
    errors = []

    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            
            dedup_key = item.get("id", "") or f"wo-{item.get('title','')[:20]}"
            
            if check_dedup(dedup_key):
                skipped += 1
                continue

            task = {
                "category": "DEL",
                "sub_type": "DEL-WO",
                "origin": "project",
                "channel": "ipd",
                "title": item.get("title", "")[:100],
                "status": STATUS_MAP.get(item.get("status", "open"), "open"),
                "owner_seat": item.get("owner", "chenxiaojiu"),
                "severity": SEV_MAP.get(item.get("severity", ""), "P2"),
                "dedup_key": dedup_key,
                "ref": f"wo-registry.jsonl#{dedup_key}",
                "acceptance_criteria": item.get("acceptance", "完成并验证"),
                "note": json.dumps(item, ensure_ascii=False)[:500],
            }

            result = register(task)
            if result.get("success"):
                migrated += 1
            else:
                if "already exists" in str(result.get("error", "")):
                    skipped += 1
                else:
                    errors.append(f"{dedup_key}: {result.get('error','')}")

    return {"source": "wo-registry", "migrated": migrated, "skipped": skipped, "errors": errors[:5]}


def migrate_requirement_board():
    """requirement-board.json ORs → DEL-REQ"""
    path = os.path.join(ROOT, "reviews-site", "data", "requirement-board.json")
    if not os.path.exists(path):
        return {"source": "requirement-board", "migrated": 0, "skipped": 0}

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    tree = data.get("tree", {})
    ors = tree.get("or", [])
    
    migrated = 0
    skipped = 0
    errors = []

    for or_item in ors:
        or_id = or_item.get("id", "")
        dedup_key = or_id
        
        if check_dedup(dedup_key):
            skipped += 1
            continue

        # 跳过 canceled-test
        if "canceled-test" in str(or_item.get("source_status", "")):
            skipped += 1
            continue

        task = {
            "category": "DEL",
            "sub_type": "DEL-REQ",
            "origin": "president",
            "channel": "ipd",
            "title": or_item.get("title", "")[:100],
            "status": STATUS_MAP.get(or_item.get("status", "proposed"), "open"),
            "owner_seat": "chenfangsi",
            "severity": "P1",
            "dedup_key": dedup_key,
            "ref": f"requirement-board.json#{or_id}",
            "acceptance_criteria": or_item.get("value", "需求实现并验收"),
            "note": f"OR: {or_item.get('title','')}\n价值: {or_item.get('value','')}\nrefs: {or_item.get('req_refs',[])}",
        }

        result = register(task)
        if result.get("success"):
            migrated += 1
        else:
            if "already exists" in str(result.get("error", "")):
                skipped += 1
            else:
                errors.append(f"{or_id}: {result.get('error','')}")

    return {"source": "requirement-board", "migrated": migrated, "skipped": skipped, "errors": errors[:5]}


def main():
    print("=" * 60)
    print("数据迁移开始")
    print("=" * 60)

    reports = []

    # 1. pending-rulings → DEC
    print("\n[1/4] pending-rulings.json → DEC...")
    r1 = migrate_pending_rulings()
    reports.append(r1)
    print(f"  迁移: {r1['migrated']}, 跳过: {r1['skipped']}")

    # 2. problem-tickets → DEL-WO/GRV
    print("\n[2/4] problem-tickets.json → DEL-WO/GRV...")
    r2 = migrate_problem_tickets()
    reports.append(r2)
    print(f"  迁移: {r2['migrated']}, 跳过: {r2['skipped']}")

    # 3. wo-registry → DEL-WO
    print("\n[3/4] wo-registry.jsonl → DEL-WO...")
    r3 = migrate_wo_registry()
    reports.append(r3)
    print(f"  迁移: {r3['migrated']}, 跳过: {r3['skipped']}")

    # 4. requirement-board ORs → DEL-REQ
    print("\n[4/4] requirement-board.json ORs → DEL-REQ...")
    r4 = migrate_requirement_board()
    reports.append(r4)
    print(f"  迁移: {r4['migrated']}, 跳过: {r4['skipped']}")

    # 汇总
    total_migrated = sum(r["migrated"] for r in reports)
    total_skipped = sum(r["skipped"] for r in reports)
    
    print("\n" + "=" * 60)
    print(f"迁移完成: 新增 {total_migrated}, 跳过 {total_skipped}")
    print("=" * 60)

    # 输出报告
    report = {
        "ts": now_iso(),
        "total_migrated": total_migrated,
        "total_skipped": total_skipped,
        "details": reports,
    }
    
    report_path = os.path.join(ROOT, "reports", "migration-report.json")
    os.makedirs(os.path.dirname(report_path), exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    
    print(f"\n报告: {report_path}")
    
    # 渲染
    subprocess.run(["python3", os.path.join(ROOT, "tools", "task-render.py")], capture_output=True)
    
    # 最终统计
    r = subprocess.run(
        ["python3", os.path.join(ROOT, "tools", "task-query.py"), "--summary"],
        capture_output=True, text=True
    )
    if r.returncode == 0:
        summary = json.loads(r.stdout).get("summary", {})
        print(f"\n最终状态:")
        print(f"  总事务: {summary.get('total', 0)}")
        print(f"  按类别: {summary.get('by_category', {})}")
        print(f"  按状态: {summary.get('by_status', {})}")
        print(f"  P0 open: {summary.get('open_by_category', {})}")


if __name__ == "__main__":
    main()
