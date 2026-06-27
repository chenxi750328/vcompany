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
    loop_notify_suppressed,
    loop_should_notify,
    record_health,
    role_config,
    wake_path,
    wake_unconsumed,
)

VC = Path(__file__).resolve().parents[1]

DEFAULT_PROMPT = (
    "小脑 wake + 总裁汇报 + 高级任务规划："
    "① python3 scripts/vp-cerebellum.py 单轮 tick；"
    "② python3 scripts/vp-wake-report.py 读 wake；"
    "③ 有未消费 .vp-brain-wake 则按 instruction 处理并 vp-wake-consume；"
    "④ 无 wake 则 python3 scripts/wo-scheduler-tick.py；"
    "⑤ 按 .cursor/skills/president-human-brief + vp-task-planning 写四段式简报到 data/human-vp/outbox/president-brief-YYYYMMDD.json；"
    "⑥ 读 data/vp-go-queue.json 更新 scheduling-input brief；"
    "禁止向总裁索要手工操作"
)


def _prompt_for_role(role: str) -> str:
    from ag_loop_health_lib import arm_path  # noqa: E402

    arm = _load_json(arm_path(role))
    custom = (arm.get("layerB") or {}).get("prompt") or arm.get("prompt")
    if isinstance(custom, str) and custom.strip():
        return custom.strip()
    return DEFAULT_PROMPT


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
        "prompt": _prompt_for_role(role)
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


def emit_heartbeat(role: str, *, kind: str = "heartbeat") -> str | None:
    cfg = role_config(role)
    prefix = cfg.get("sentinelPrefix") or "AGENT_LOOP_WAKE"
    wp = wake_path(role)

    idle = _idle_health_emit(role, 0)
    if idle:
        line = f"{idle['prefix']} " + json.dumps(idle["payload"], ensure_ascii=False)
        record_health(role, kind="idle_health", reason="idle_health_check")
        return line

    if loop_notify_suppressed(role):
        import subprocess

        subprocess.run(
            [sys.executable, str(VC / "scripts" / "vp-wake-consume.py"), "--note", "loop_idle_suppress"],
            cwd=VC,
            check=False,
        )
        record_health(role, kind="idle_skip", reason="need_human+m0_roster_stall")
        return None

    if not loop_should_notify(role):
        record_health(role, kind="idle_skip", reason="no_unconsumed_wake")
        return None

    data = _load_json(wp)
    payload = {
        "prompt": _prompt_for_role(role),
        "ts": datetime.now().astimezone().isoformat(),
        "role": role,
        "heartbeat": True,
        "wakeFile": str(wp),
        "reason": (data or {}).get("reason", "heartbeat"),
    }
    record_health(role, kind=kind, reason=payload.get("reason"))
    return f"{prefix} " + json.dumps(payload, ensure_ascii=False)


def main() -> int:
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--role", required=True)
    p.add_argument("--kind", default="heartbeat")
    args = p.parse_args()
    line = emit_heartbeat(args.role, kind=args.kind)
    if line:
        print(line, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
