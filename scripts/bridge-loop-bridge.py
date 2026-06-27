#!/usr/bin/env python3
"""桥接 loop 桥 — 0 TOKEN；轮询 processing/inbox，hook 停后重新武装 wake + stdout 哨兵。

与 bridge-cursor-wake hook 双轨：
  - hook：sessionStart 注入 + stop 短链续作（有 loop_limit）
  - loop：积压仍在且 hook 耗尽时，周期性 rearm .bridge-wake.json

用法（陈方思/柱 IDE 终端一行启动）：
  python3 scripts/bridge-ide-start.py chenfangsi
  # 或
  python3 scripts/bridge-loop-bridge.py chenfangsi

notify_on_output 可选（loop 会周期性打印哨兵）：
  pattern: ^AGENT_LOOP_WAKE_(chenfangsi|chenfangzhu)
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
_SCRIPTS = VC / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from bridge_loop_lib import BRIDGE_CHANNELS, tick_all, tick_channel  # noqa: E402
from bridge_wake_store import LOOP_SENTINEL_LOG  # noqa: E402

STATE = VC / "data" / ".bridge-loop-bridge.state"
POLL = int(os.environ.get("BRIDGE_LOOP_POLL_SEC", "15"))


def log(msg: str) -> None:
    ts = datetime.now().astimezone().strftime("%H:%M:%S")
    print(f"[{ts}] [bridge-loop] {msg}", flush=True)


def load_state() -> dict:
    if not STATE.is_file():
        return {"last_tick": None, "rearm_total": 0}
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"last_tick": None, "rearm_total": 0}


def save_state(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    channels = BRIDGE_CHANNELS
    if len(sys.argv) > 1 and sys.argv[1] in BRIDGE_CHANNELS:
        channels = (sys.argv[1],)
    os.makedirs(VC / "data", exist_ok=True)
    log(f"up; poll={POLL}s; channels={list(channels)}; sentinel={LOOP_SENTINEL_LOG}")

    if "--once" in sys.argv:
        st = load_state()
        n = 0
        for ch in channels:
            res = tick_channel(ch, emit_stdout=True)
            if res.get("action") == "rearmed":
                n += 1
        st["last_tick"] = datetime.now().astimezone().isoformat()
        st["rearm_total"] = int(st.get("rearm_total") or 0) + n
        save_state(st)
        log(f"once rearmed={n}")
        return

    while True:
        st = load_state()
        n = 0
        for ch in channels:
            res = tick_channel(ch, emit_stdout=True)
            if res.get("action") == "rearmed":
                n += 1
                log(f"{ch} rearm task={res.get('taskId')} pending={res.get('pending')}")
        if n:
            st["rearm_total"] = int(st.get("rearm_total") or 0) + n
        st["last_tick"] = datetime.now().astimezone().isoformat()
        save_state(st)
        time.sleep(POLL)


if __name__ == "__main__":
    main()
