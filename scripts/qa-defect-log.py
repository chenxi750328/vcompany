#!/usr/bin/env python3
"""登记 QA 缺陷（TR1 起观测 · 关联评审/benchmark）。"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "data/qa-defect-log.jsonl"
TZ = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%dT%H:%M:%S%z")


def cmd_add(args: argparse.Namespace) -> int:
    entry = {
        "id": args.id or f"DEF-{datetime.now(TZ).strftime('%Y%m%d%H%M%S')}",
        "at": now_iso(),
        "severity": args.severity,
        "metricId": args.metric,
        "artifact": args.artifact,
        "summary": args.summary,
        "owner": args.owner,
        "agentId": args.agent_id,
        "status": "open",
        "phase": args.phase or "TR1",
    }
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    print(f"logged {entry['id']}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    if not LOG.is_file():
        print("[]")
        return 0
    rows = []
    for line in LOG.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    if args.status:
        rows = [r for r in rows if r.get("status") == args.status]
    if args.metric:
        rows = [r for r in rows if r.get("metricId") == args.metric]
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


def cmd_summary(_: argparse.Namespace) -> int:
    rows = []
    if LOG.is_file():
        for line in LOG.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    open_by_metric: dict[str, int] = {}
    for r in rows:
        if r.get("status") == "open":
            m = r.get("metricId", "unknown")
            open_by_metric[m] = open_by_metric.get(m, 0) + 1
    print(json.dumps({"openTotal": sum(open_by_metric.values()), "openByMetric": open_by_metric}, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="QA defect log (establishing baseline)")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add")
    a.add_argument("--id")
    a.add_argument("--severity", default="P2", choices=["P0", "P1", "P2", "P3"])
    a.add_argument("--metric", required=True, help="e.g. DOC-REVIEW-FINDING")
    a.add_argument("--artifact", required=True)
    a.add_argument("--summary", required=True)
    a.add_argument("--owner", default="vp")
    a.add_argument("--agent-id")
    a.add_argument("--phase", default="TR1")
    a.set_defaults(func=cmd_add)

    l = sub.add_parser("list")
    l.add_argument("--status")
    l.add_argument("--metric")
    l.set_defaults(func=cmd_list)

    s = sub.add_parser("summary")
    s.set_defaults(func=cmd_summary)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
