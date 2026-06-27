#!/usr/bin/env python3
"""初始化工单 Agent 执行器（试跑或真实工单切换）。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from cursor_agent_run_lib import (  # noqa: E402
    REGISTRY,
    VC,
    clear_run_status,
    init_execution_state,
    _load,
    _save,
)

ACTIVE = VC / "data" / "cursor-active-work-order.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wo", required=True, help="工单 ID，如 WO-TEST-AGENT-RUNNER-01")
    ap.add_argument("--reset", action="store_true", help="清空执行状态与 Agent 回执")
    ap.add_argument("--mode", default="test", choices=["test", "production"])
    args = ap.parse_args()

    wo_id = args.wo.strip()
    if args.reset:
        clear_run_status()
        state_path = VC / "data" / "wo-agent-execution-state" / f"{wo_id}.json"
        if state_path.is_file():
            state_path.unlink()

    state = init_execution_state(wo_id, reset=True)

    wo_path = VC / "data" / "work-orders" / f"{wo_id}.json"
    if wo_path.is_file():
        wo = _load(wo_path)
        wo["status"] = "executing"
        wo["updatedAt"] = state["startedAt"]
        wo["progressNote"] = f"agent-executor init {state['startedAt'][:16]}"
        _save(wo_path, wo)

    reg = _load(REGISTRY)
    reg["activeWoId"] = wo_id
    wos = reg.setdefault("workOrders", {})
    wos[wo_id] = {"enabled": True, "mode": args.mode, "activatedAt": state["startedAt"]}
    reg["updatedAt"] = state["startedAt"]
    _save(REGISTRY, reg)

    active = {
        "schemaVersion": "cursor-active-work-order-v1",
        "woId": wo_id,
        "activatedBy": "wo-agent-executor-init",
        "activatedAt": state["startedAt"],
        "reason": "agent_executor",
        "contract": f"data/work-orders/{wo_id}.json",
        "executionState": f"data/wo-agent-execution-state/{wo_id}.json",
        "executionLog": "data/cursor-agent-execution-log.jsonl",
        "status": "active",
    }
    _save(ACTIVE, active)

    print(json.dumps({"ok": True, "woId": wo_id, "currentNodeId": state.get("currentNodeId"), "state": state}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
