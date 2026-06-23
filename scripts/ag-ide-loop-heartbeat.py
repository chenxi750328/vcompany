#!/usr/bin/env python3
"""IDE 内置 /loop fallback tick：打 notify 哨兵 + 写 health jsonl + 可选 idle_health。"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from ag_loop_health_lib import (  # noqa: E402
    _load_json,
    health_log_path,
    record_health,
    role_config,
    wake_path,
    wake_unconsumed,
)

VC = Path(__file__).resolve().parents[1]

DEFAULT_PROMPT = (
    "先 python3 scripts/vp-wake-report.py 读 label（VP）或读 wake 真源；"
    "有未消费 wake 则按 instruction 回执；无 wake 则 tick/executor；"
    "president M0.0 only need_human"
)


def _state_path(role: str) -> Path:
    cfg = role_config(role)
    rel = cfg.get("stateFile")
    if rel:
        p = Path(rel)
        return p if p.is_absolute() else VC / p
    return health_log_path(role).parent / f".vcloop-{role}-idle-state.json"


def _idle_health_emit(role: str, idle_sec: int) -> dict | None:
    cfg = role_config(role)
    threshold = int(cfg.get("idleHealthSec") or 3600)
    st_path = _state_path(role)
    st = _load_json(st_path) if st_path.is_file() else {}
    idle_since = st.get("idle_since")
    now = datetime.now().astimezone()
    if wake_unconsumed(role):
        st["idle_since"] = None
        st_path.parent.mkdir(parents=True, exist_ok=True)
        st_path.write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return None
    if not idle_since:
        st["idle_since"] = now.isoformat()
        st_path.parent.mkdir(parents=True, exist_ok=True)
        st_path.write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return None
    try:
        age = (now - datetime.fromisoformat(idle_since)).total_seconds()
    except ValueError:
        age = 0
    if age < threshold:
        return None
    prefix = cfg.get("sentinelPrefix") or "AGENT_LOOP_WAKE"
    payload = {
        "prompt": DEFAULT_PROMPT
        + f"；已连续 idle 约 {int(age // 60)} 分钟，复核 LOOP/notify 是否仍绑本聊天",
        "reason": "idle_health_check",
        "role": role,
        "wakeFile": str(wake_path(role)),
        "ts": now.isoformat(),
        "idleSec": int(age),
    }
    st["idle_since"] = None
    st_path.write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    record_health(role, kind="idle_health", idleSec=int(age))
    return {"prefix": prefix, "payload": payload}


def emit_heartbeat(role: str, *, kind: str = "heartbeat") -> str:
    cfg = role_config(role)
    prefix = cfg.get("sentinelPrefix") or "AGENT_LOOP_WAKE"
    wp = wake_path(role)
    payload = {
        "prompt": DEFAULT_PROMPT,
        "ts": datetime.now().astimezone().isoformat(),
        "role": role,
        "heartbeat": True,
    }
    if wp.is_file():
        data = _load_json(wp)
        payload["wakeFile"] = str(wp)
        payload["reason"] = (data or {}).get("reason", "heartbeat")
        if (data.get("cursor") or {}).get("consumed"):
            payload["note"] = "wake_present_but_consumed"
    else:
        payload["reason"] = "heartbeat"
        payload["wakeFile"] = None

    idle = _idle_health_emit(role, 0)
    if idle:
        line = f"{idle['prefix']} " + json.dumps(idle["payload"], ensure_ascii=False)
        return line

    record_health(role, kind=kind, reason=payload.get("reason"))
    return f"{prefix} " + json.dumps(payload, ensure_ascii=False)


def main() -> int:
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--role", required=True)
    p.add_argument("--kind", default="heartbeat")
    args = p.parse_args()
    print(emit_heartbeat(args.role, kind=args.kind), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
