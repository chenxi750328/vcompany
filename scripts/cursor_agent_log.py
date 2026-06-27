#!/usr/bin/env python3
"""Cursor Agent 执行台账 — 每条进展须对应 tool/脚本，不靠聊天。"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
LOG = VC / "data" / "cursor-agent-execution-log.jsonl"
ACTIVE = VC / "data" / "cursor-active-work-order.json"


def append_entry(*, kind: str, action: str, evidence: str = "", exit_code: int | None = None, extra: dict | None = None) -> dict:
    active = {}
    if ACTIVE.is_file():
        try:
            active = json.loads(ACTIVE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    row = {
        "ts": datetime.now().astimezone().isoformat(),
        "woId": active.get("woId"),
        "kind": kind,
        "action": action,
        "evidence": evidence,
        "by": "cursor-agent-session",
    }
    if exit_code is not None:
        row["exitCode"] = exit_code
    if extra:
        row.update(extra)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: cursor_agent_log.py <kind> <action> [evidence] [exitCode]", file=sys.stderr)
        return 2
    ev = sys.argv[3] if len(sys.argv) > 3 else ""
    ec = int(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4].lstrip("-").isdigit() else None
    row = append_entry(kind=sys.argv[1], action=sys.argv[2], evidence=ev, exit_code=ec)
    print(json.dumps(row, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
