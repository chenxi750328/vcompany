#!/usr/bin/env python3
"""Agent 执行回执 CLI — 小脑读此文件分支，不读聊天。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from cursor_agent_run_lib import (  # noqa: E402
    active_wo_id,
    clear_run_status,
    write_run_status,
)


def main() -> int:
    ap = argparse.ArgumentParser(description="Agent 执行回执")
    ap.add_argument("status", choices=["in_progress", "done", "need_human", "need_dag_change", "idle", "clear"])
    ap.add_argument("node_id", nargs="?", default="")
    ap.add_argument("message", nargs="?", default="")
    ap.add_argument("--wo", default="")
    ap.add_argument("--scope", default="runtime_only", choices=["runtime_only", "needs_president"])
    ap.add_argument("--runtime-dag", default="", help="JSON file path for runtime dag patch")
    args = ap.parse_args()

    if args.status == "clear":
        clear_run_status()
        print(json.dumps({"ok": True, "cleared": True}, ensure_ascii=False))
        return 0

    wo_id = (args.wo or active_wo_id() or "").strip()
    if not wo_id:
        print("error: no active wo (--wo or agent-executor-registry)", file=sys.stderr)
        return 2
    if not args.node_id:
        print("error: node_id required", file=sys.stderr)
        return 2

    extra = {}
    if args.status == "need_dag_change":
        extra["scope"] = args.scope
        if args.runtime_dag:
            p = Path(args.runtime_dag)
            if p.is_file():
                extra["runtimeDag"] = json.loads(p.read_text(encoding="utf-8"))

    row = write_run_status(
        wo_id=wo_id,
        node_id=args.node_id,
        status=args.status,
        message=args.message,
        extra=extra or None,
    )
    print(json.dumps(row, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
