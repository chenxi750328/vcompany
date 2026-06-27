#!/usr/bin/env python3
"""AR-COMP-SCHEDULER-001 统一 tick — WO 推进 + M0 roster + agent_executor。

vp-console 通过 subprocess 调用本脚本，读 data/ops/scheduler-last-tick.json 快照。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
VC = _SCRIPTS.parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

SCHEDULER_LAST_TICK = VC / "data/ops/scheduler-last-tick.json"


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _save(p: Path, d: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def tick_scheduler() -> dict:
    out: dict = {
        "ok": True,
        "component": "AR-COMP-SCHEDULER-001",
        "publishedAt": _now(),
        "woAdvance": {"ok": True, "results": [], "actions": []},
        "m0Roster": {"ok": True, "needs_vp": False},
        "agentExecutor": {"ok": True, "needs_wake": False},
        "needs_wake": False,
        "errors": [],
    }

    try:
        from wo_advance_lib import tick_all_active_wos  # noqa: E402

        results = tick_all_active_wos()
        actions = [
            f"{r['woId']}:{r['actions']}"
            for r in results
            if r.get("actions")
        ]
        out["woAdvance"] = {"ok": True, "results": results, "actions": actions}
    except Exception as e:
        out["ok"] = False
        out["errors"].append(f"wo_advance:{e}")
        out["woAdvance"] = {"ok": False, "error": str(e)}

    try:
        from m0_roster_tick_lib import tick_m0_roster  # noqa: E402

        m0 = tick_m0_roster()
        out["m0Roster"] = m0
    except Exception as e:
        out["ok"] = False
        out["errors"].append(f"m0_roster:{e}")
        out["m0Roster"] = {"ok": False, "error": str(e), "needs_vp": False}

    try:
        from cursor_agent_run_lib import (  # noqa: E402
            build_wake_instruction,
            publish_scheduler_tick_snapshot,
            tick_agent_executor,
        )

        agent = tick_agent_executor()
        agent.setdefault("ok", True)
        publish_scheduler_tick_snapshot(agent)
        if agent.get("needs_wake"):
            agent["wakeInstruction"] = build_wake_instruction(agent)
        out["agentExecutor"] = agent
        out["needs_wake"] = bool(
            agent.get("needs_wake")
            and not agent.get("stalled")
            and not agent.get("paused")
            and not agent.get("completed")
        )
    except Exception as e:
        out["ok"] = False
        out["errors"].append(f"agent_executor:{e}")
        out["agentExecutor"] = {"ok": False, "error": str(e), "needs_wake": False}

    out["publishedAt"] = _now()
    _save(SCHEDULER_LAST_TICK, out)
    return out


def main() -> int:
    out = tick_scheduler()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
