#!/usr/bin/env python3
"""工单 Agent 执行器 tick — 小脑/CLI 调用。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from cursor_agent_run_lib import (  # noqa: E402
    build_wake_instruction,
    publish_scheduler_tick_snapshot,
    tick_agent_executor,
)


def main() -> int:
    out = tick_agent_executor()
    out.setdefault("ok", True)
    publish_scheduler_tick_snapshot(out)
    if out.get("needs_wake"):
        out["wakeInstruction"] = build_wake_instruction(out)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
