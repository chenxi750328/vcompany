#!/usr/bin/env python3
"""VP loop 桥 — 0 TOKEN；轮询 .vp-loop-sentinel.jsonl，stdout 打印哨兵唤醒 IDE。

用法（Cursor 后台 shell + notify_on_output）：
  python3 scripts/vp-loop-bridge.py
  pattern: ^AGENT_LOOP_WAKE_vp

与 .vp-brain-wake + hook 双轨：文件兜底，stdout 事件门控更可靠。
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
SENTINEL_LOG = VC / "data" / ".vp-loop-sentinel.jsonl"
STATE = VC / "data" / ".vp-loop-bridge.state"
SENTINEL = "AGENT_LOOP_WAKE_vp"
POLL = int(os.environ.get("VP_LOOP_POLL_SEC", "10"))


def log(msg: str) -> None:
    ts = datetime.now().astimezone().strftime("%H:%M:%S")
    print(f"[{ts}] [vp-loop-bridge] {msg}", flush=True)


def load_state() -> dict:
    if not STATE.is_file():
        return {"offset": 0, "last_ts": None}
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"offset": 0, "last_ts": None}


def save_state(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


def emit_wake(row: dict) -> None:
    payload = {
        "reason": row.get("reason"),
        "debate_id": row.get("debate_id"),
        "topic": row.get("topic"),
        "orderId": row.get("orderId"),
        "wakeFile": row.get("wakeFile"),
        "prompt": (row.get("prompt") or "")[:300],
        "ts": row.get("ts"),
    }
    print(f"{SENTINEL} " + json.dumps(payload, ensure_ascii=False), flush=True)


def drain_new() -> int:
    if not SENTINEL_LOG.is_file():
        return 0
    st = load_state()
    offset = int(st.get("offset") or 0)
    data = SENTINEL_LOG.read_bytes()
    if offset > len(data):
        offset = 0
    chunk = data[offset:].decode("utf-8", errors="replace")
    lines = [ln for ln in chunk.splitlines() if ln.strip()]
    n = 0
    for line in lines:
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        emit_wake(row)
        n += 1
        st["last_ts"] = row.get("ts")
    if lines:
        st["offset"] = len(data)
        save_state(st)
    return n


def main() -> None:
    os.makedirs(VC / "data", exist_ok=True)
    log(f"up; poll={POLL}s; log={SENTINEL_LOG}")
    if "--once" in sys.argv:
        n = drain_new()
        log(f"once emitted={n}")
        return
    while True:
        n = drain_new()
        if n:
            log(f"emitted {n} sentinel(s)")
        time.sleep(POLL)


if __name__ == "__main__":
    main()
