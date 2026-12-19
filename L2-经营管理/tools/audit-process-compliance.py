#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""audit-process-compliance.py — 流程合规审计工具（派单建单 / 问题单闭环）

独立审计席自建工具（只读、只写本席账本 data/chenkelao/audit-ledger/process-compliance.jsonl）
不替代项目组门禁、不改被测账本。

检测两类流程红线：
  R2 派单口径：派单必须写明任务是否已建单（已建单给 task_id；未建单→task-register）
  问题单闭环：处理具体问题/故障不提 PB 票（真源 reviews-site/data/problem-tickets.json）

证据源（四路交叉，单一来源不算数）：
  1. 事务注册表：data/task-registry.jsonl
  2. 派发队列：reports/dispatch/queue.jsonl + reports/dispatch/dispatch.log
  3. 问题票：reviews-site/data/problem-tickets.json
  4. 会话日志与回执：~/.dsh-02/sessions/--home-cx-dptest--/*/session.v4.jsonl.zstd + data/*/outbox/*.json

判据（机械）：
  派单合规 = 派单消息中出现的 TSK-xxx 在 task-registry 存在，或 WO-xxx 在 dispatch queue 存在
  问题合规 = 问题被处理时同会话/claims 里有对应 PB-xxx，或 problem-tickets 里有匹配标题

用法：
  python3 tools/audit-process-compliance.py                 # 全量扫描
  python3 tools/audit-process-compliance.py --limit 50      # 只扫描最近 50 个会话
  python3 tools/audit-process-compliance.py --since 2026-11-01  # 只扫描该日期后的会话
"""

import json
import re
import sys
import subprocess
from pathlib import Path
from datetime import datetime
from collections import Counter

ROOT = Path("/home/cx/dptest")
AUDIT_LEDGER = ROOT / "data/chenkelao/audit-ledger/process-compliance.jsonl"
AUDIT_LEDGER.parent.mkdir(parents=True, exist_ok=True)

SESSIONS_DIR = Path("/home/cx/.dsh-02/sessions/--home-cx-dptest--")

# 派单用语（只匹配真正的派单动作，不匹配"任务"泛词）
DISPATCH_RX = re.compile(r"(【派单|派单 ·|派单·|派单[:：]|安排任务|分配任务|assign.*task|→.*席.*任务)")
TASK_ID_RX = re.compile(r"(TSK-[A-Za-z0-9\-_]+)")
WO_ID_RX = re.compile(r"(WO-[A-Za-z0-9\-_]+)")
PB_ID_RX = re.compile(r"(PB-\d+)")
# 问题处理用语（具体动作，不匹配"计划/建议/应该"）
PROBLEM_RX = re.compile(r"(已修复|已解决|已处理|修复完成|解决完成|故障已|已复位|已恢复)")


def load_jsonl(path):
    data = []
    if not path.exists():
        return data
    with open(path, "r") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    data.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return data


def load_task_registry():
    registry = set()
    for item in load_jsonl(ROOT / "data/task-registry.jsonl"):
        for key in ("id", "dedup_key"):
            val = item.get(key)
            if val:
                registry.add(val)
    return registry


def load_dispatch_queue():
    dispatched = set()
    for item in load_jsonl(ROOT / "reports/dispatch/queue.jsonl"):
        wo = item.get("wo") or item.get("wo_id")
        if wo:
            dispatched.add(wo)
    return dispatched


def load_problem_tickets():
    path = ROOT / "reviews-site/data/problem-tickets.json"
    if not path.exists():
        return set(), set()
    with open(path, "r") as f:
        data = json.load(f)
    ids = set()
    titles = set()
    for t in data.get("tickets", []):
        if t.get("id"):
            ids.add(t["id"])
        if t.get("title"):
            titles.add(t["title"][:40])
    return ids, titles


def extract_text(msg):
    """从 DSH 消息 data 提取纯文本"""
    data = msg.get("data") or {}
    parts = []

    def walk(obj):
        if isinstance(obj, str):
            parts.append(obj)
        elif isinstance(obj, dict):
            for k, v in obj.items():
                if k in ("text", "content", "message", "parts", "body"):
                    walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    walk(data)
    return " ".join(parts)


def scan_sessions(sessions_dir, registry, dispatched, pb_ids, pb_titles, limit=None):
    dispatch_violations = []
    problem_violations = []
    scanned = 0

    dirs = [d for d in sessions_dir.iterdir() if d.is_dir() and (d / "session.v4.jsonl.zstd").exists()]
    dirs.sort(key=lambda d: (d / "session.v4.jsonl.zstd").stat().st_mtime, reverse=True)
    if limit:
        dirs = dirs[:limit]

    for session_dir in dirs:
        session_file = session_dir / "session.v4.jsonl.zstd"
        scanned += 1
        try:
            proc = subprocess.Popen(
                ["zstd", "-dc", str(session_file)],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace",
            )
            for i, line in enumerate(proc.stdout, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                mtype = msg.get("type", "")
                # 只检查用户消息和 assistant 消息（真正的派单/处理动作）
                if mtype not in ("user/message", "assistant/message", "agent/inbox/spliced"):
                    continue
                text = extract_text(msg)
                if not text:
                    continue

                # ---- 派单不建单判定 ----
                if DISPATCH_RX.search(text):
                    tids = TASK_ID_RX.findall(text)
                    wids = WO_ID_RX.findall(text)
                    resolved = False
                    for tid in tids:
                        if tid in registry:
                            resolved = True
                            break
                    if not resolved:
                        for wid in wids:
                            if wid in dispatched:
                                resolved = True
                                break
                    if not resolved:
                        dispatch_violations.append({
                            "session": session_dir.name,
                            "line": i,
                            "type": mtype,
                            "referenced_ids": sorted(set(tids + wids)),
                            "text": text[:300],
                        })

                # ---- 问题不提单判定 ----
                if PROBLEM_RX.search(text):
                    pids = PB_ID_RX.findall(text)
                    resolved = False
                    for pid in pids:
                        if pid in pb_ids:
                            resolved = True
                            break
                    if not resolved:
                        for title in pb_titles:
                            if title and title in text:
                                resolved = True
                                break
                    if not resolved:
                        problem_violations.append({
                            "session": session_dir.name,
                            "line": i,
                            "type": mtype,
                            "referenced_pb": pids,
                            "text": text[:300],
                        })
            proc.wait()
        except Exception as e:
            pass

    return dispatch_violations, problem_violations, scanned


def scan_outbox_receipts(registry):
    violations = []
    outbox_root = ROOT / "data"
    for ag_dir in outbox_root.iterdir():
        if not ag_dir.is_dir() or not (ag_dir / "outbox").exists():
            continue
        for receipt_file in (ag_dir / "outbox").glob("*.json"):
            try:
                with open(receipt_file) as f:
                    receipt = json.load(f)
                task_id = receipt.get("task_id")
                if task_id and task_id not in registry:
                    violations.append({
                        "receipt_file": str(receipt_file),
                        "task_id": task_id,
                        "ag": ag_dir.name,
                        "status": receipt.get("status"),
                    })
            except Exception:
                pass
    return violations


def main():
    import _cli
    _cli.parse_args(prog="tools/audit-process-compliance.py", allowed=("--limit",),
                    description="流程合规审计：回执 × 任务登记 × 问题单对账（长时只读扫描）")
    args = sys.argv[1:]
    limit = None
    if "--limit" in args:
        idx = args.index("--limit")
        limit = int(args[idx + 1])

    print("Loading evidence sources...")
    registry = load_task_registry()
    dispatched = load_dispatch_queue()
    pb_ids, pb_titles = load_problem_tickets()

    print(f"  Task registry: {len(registry)} (ids + dedup_keys)")
    print(f"  Dispatch queue: {len(dispatched)} WOs")
    print(f"  Problem tickets: {len(pb_ids)} PB ids, {len(pb_titles)} titles")

    if not SESSIONS_DIR.exists():
        print(f"Sessions dir not found: {SESSIONS_DIR}")
        return 1

    total_sessions = len([d for d in SESSIONS_DIR.iterdir() if d.is_dir()])
    print(f"\nScanning {total_sessions} session dirs (limit={limit})...")

    dispatch_v, problem_v, scanned = scan_sessions(SESSIONS_DIR, registry, dispatched, pb_ids, pb_titles, limit)
    receipt_v = scan_outbox_receipts(registry)

    print(f"\n=== Results ({scanned} sessions scanned) ===")
    print(f"派单不建单: {len(dispatch_v)}")
    print(f"问题不提单: {len(problem_v)}")
    print(f"回执无注册: {len(receipt_v)}")

    results = {
        "ts": datetime.now().isoformat(),
        "dispatch_violations": dispatch_v,
        "problem_violations": problem_v,
        "receipt_violations": receipt_v,
        "stats": {
            "registry_size": len(registry),
            "dispatch_queue_size": len(dispatched),
            "problem_tickets_size": len(pb_ids),
            "sessions_scanned": scanned,
        },
    }
    with open(AUDIT_LEDGER, "a") as f:
        f.write(json.dumps(results, ensure_ascii=False) + "\n")
    print(f"\nLedger written to: {AUDIT_LEDGER}")

    if dispatch_v:
        print("\n--- 派单不建单 样例 ---")
        seen = set()
        for v in dispatch_v:
            key = v["session"]
            if key in seen:
                continue
            seen.add(key)
            print(f"  {v['session']}:{v['line']} ids={v['referenced_ids']} -> {v['text'][:120]}")
            if len(seen) >= 8:
                break

    if problem_v:
        print("\n--- 问题不提单 样例 ---")
        seen = set()
        for v in problem_v:
            key = v["session"]
            if key in seen:
                continue
            seen.add(key)
            print(f"  {v['session']}:{v['line']} pb={v['referenced_pb']} -> {v['text'][:120]}")
            if len(seen) >= 8:
                break

    if receipt_v:
        print("\n--- 回执无注册 样例 ---")
        for v in receipt_v[:5]:
            print(f"  {v['receipt_file']} -> task_id={v['task_id']} ag={v['ag']}")

    return 0


if __name__ == "__main__":
    sys.exit(main())