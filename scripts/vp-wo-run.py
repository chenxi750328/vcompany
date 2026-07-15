#!/usr/bin/env python3
"""VP WO 观测 — build_status 供系统测 SYS-02/03。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from vcompany_paths import VC

EXEC_DIR = VC / "data" / "wo-agent-execution-state"
WO_DIR = VC / "data" / "work-orders"


def _load(path: Path) -> dict:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _runtime_dag(wo: dict, state: dict) -> list:
    rd = state.get("runtimeDag")
    if isinstance(rd, list) and rd:
        return rd
    return (wo.get("workflow") or {}).get("dag") or []


def _node_by_id(dag: list, node_id: str | None) -> dict | None:
    if not node_id:
        return None
    for n in dag:
        if n.get("id") == node_id:
            return n
    return None


def build_status(*, wo_id: str) -> dict[str, Any]:
    state = _load(EXEC_DIR / f"{wo_id}.json")
    wo = _load(WO_DIR / f"{wo_id}.json")
    dag = _runtime_dag(wo, state)
    current_id = state.get("currentNodeId")
    current = _node_by_id(dag, current_id) or {}
    ent = (state.get("nodes") or {}).get(current_id or "") or {}
    member_id = (current.get("memberId") or "").strip()

    waiting = False
    if ent.get("dispatchTaskId"):
        try:
            from wo_dag_tick_lib import dispatch_effective  # noqa: WPS433

            waiting = dispatch_effective(ent)
        except ImportError:
            dr = ent.get("dispatchResult") or {}
            waiting = bool(dr.get("ok") or dr.get("path"))

    return {
        "woId": wo_id,
        "currentNodeId": current_id,
        "memberId": member_id,
        "waitingDispatch": waiting,
        "nodeStatus": ent.get("status"),
        "dispatchTaskId": ent.get("dispatchTaskId"),
    }


def cmd_status(args: argparse.Namespace) -> int:
    active_path = VC / "data" / "cursor-active-work-order.json"
    active = _load(active_path)
    wo_id = (args.wo_id or active.get("woId") or "").strip()
    if not wo_id:
        print(json.dumps({"error": "no_active_wo"}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(build_status(wo_id=wo_id), ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="VP WO run / status")
    sub = p.add_subparsers(dest="cmd")
    st = sub.add_parser("status")
    st.add_argument("--wo-id", dest="wo_id", default="")
    st.set_defaults(func=cmd_status)
    args = p.parse_args()
    if not args.cmd:
        p.print_help()
        return 1
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
