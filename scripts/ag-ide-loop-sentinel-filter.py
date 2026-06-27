#!/usr/bin/env python3
"""stdin 过滤 sentinel 行：idle / 已消费时不打 AGENT_LOOP_WAKE_*（避免 notify 空转）。"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from ag_loop_health_lib import (  # noqa: E402
    loop_notify_suppressed,
    loop_should_notify,
    role_config,
    wake_unconsumed,
)

VC = Path(__file__).resolve().parents[1]


def _silent_consume(note: str) -> None:
    subprocess.run(
        [sys.executable, str(VC / "scripts" / "vp-wake-consume.py"), "--note", note],
        cwd=VC,
        check=False,
    )


def main() -> int:
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--role", required=True)
    args = p.parse_args()
    cfg = role_config(args.role)
    prefix = cfg.get("sentinelPrefix") or "AGENT_LOOP_WAKE"

    for raw in sys.stdin:
        line = raw.rstrip("\n")
        if not line:
            continue
        if loop_should_notify(args.role):
            print(f"{prefix} {line}", flush=True)
            continue
        ts = datetime.now().astimezone().strftime("%H:%M:%S")
        if loop_notify_suppressed(args.role):
            _silent_consume("loop_idle_suppress")
            print(
                f"[{ts}] [loop] idle suppress role={args.role} (need_human+m0_roster_stall)",
                file=sys.stderr,
                flush=True,
            )
        elif not wake_unconsumed(args.role):
            try:
                row = json.loads(line)
                reason = row.get("reason", "?")
            except json.JSONDecodeError:
                reason = "?"
            print(
                f"[{ts}] [loop] skip notify role={args.role} no unconsumed wake reason={reason}",
                file=sys.stderr,
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
