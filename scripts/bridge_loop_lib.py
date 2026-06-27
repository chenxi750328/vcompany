"""桥接 loop 共享逻辑 — hook 续作耗尽后由 loop 重新武装 wake + 哨兵。"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
_SCRIPTS = VC / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from bridge_wake_store import (  # noqa: E402
    BRIDGE_CHANNELS,
    emit_loop_sentinel,
    load_wake,
    write_wake,
)

CONFIG = VC / "data" / "vp-bridge-config.json"
DEEP_TYPES = {
    "deep_review",
    "debate",
    "互搏",
    "market_insight",
    "syseng_inspection",
    "bridge_health",
    "interview",
    "role_interview",
    "meeting",
    "quad-sync",
    "turn",
}

COOLDOWN_SEC = int(os.environ.get("BRIDGE_LOOP_COOLDOWN_SEC", "300"))
MAX_HOOK_FOLLOWUPS = int(os.environ.get("BRIDGE_HOOK_MAX_FOLLOWUPS", "5"))


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def channel_root(ch_id: str) -> Path | None:
    cfg = load_json(CONFIG) or {}
    ch = (cfg.get("channels") or {}).get(ch_id)
    if not ch:
        return None
    rel = ch.get("bridgeRoot", "")
    return Path(rel) if os.path.isabs(rel) else VC / rel


def list_pending(channel: str) -> list[tuple[Path, dict]]:
    root = channel_root(channel)
    if not root:
        return []
    pending: list[tuple[Path, dict]] = []
    for sub in ("processing", "inbox"):
        d = root / sub
        if not d.is_dir():
            continue
        for tf in sorted(d.glob("*.json")):
            try:
                task = json.loads(tf.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            try:
                from interview_gate_lib import is_interview_task, task_still_pending  # noqa: E402
                if not task_still_pending(root, task, task.get("id") or tf.stem, channel=channel):
                    continue
            except Exception:
                pass
            ttype = task.get("taskType", "routine")
            if sub == "inbox" and ttype not in DEEP_TYPES:
                continue
            pending.append((tf, task))
    return pending


def _cooldown_ok(wake: dict | None) -> bool:
    if not wake:
        return True
    ts = (wake.get("cursor") or {}).get("last_hook_at") or wake.get("ts")
    if not ts:
        return True
    try:
        elapsed = (datetime.now().astimezone() - datetime.fromisoformat(ts)).total_seconds()
        return elapsed >= COOLDOWN_SEC
    except ValueError:
        return True


def _need_rearm(channel: str, pending: list, wake: dict | None) -> bool:
    if not pending:
        return False
    if not wake:
        return True
    cur = wake.get("cursor") or {}
    followups = int(cur.get("followup_count") or cur.get("followup_sent", False))
    return followups >= MAX_HOOK_FOLLOWUPS


def tick_channel(channel: str, emit_stdout: bool = True) -> dict:
    if channel not in BRIDGE_CHANNELS:
        return {"action": "skip", "reason": "unknown_channel"}
    pending = list_pending(channel)
    wake = load_wake(channel)
    if not _need_rearm(channel, pending, wake):
        return {"action": "idle", "channel": channel}
    if not _cooldown_ok(wake):
        return {"action": "cooldown", "channel": channel}
    tf, task = pending[0]
    tid = task.get("id") or tf.stem
    write_wake(channel, task, str(tf), reason="loop_rearm")
    row = {
        "reason": "loop_rearm",
        "taskId": tid,
        "taskType": task.get("taskType"),
        "model_hint": task.get("model_hint"),
        "taskfile": str(tf),
    }
    emit_loop_sentinel(channel, row)
    if emit_stdout:
        cfg = load_json(CONFIG) or {}
        ch_cfg = (cfg.get("channels") or {}).get(channel) or {}
        sentinel = ch_cfg.get("wakeSentinel") or f"AGENT_LOOP_WAKE_{channel}"
        print(f"{sentinel} " + json.dumps(row, ensure_ascii=False), flush=True)
    return {"action": "rearmed", "channel": channel, "taskId": tid}


def tick_all(*, emit_stdout: bool = True) -> list[dict]:
    results = []
    for ch in BRIDGE_CHANNELS:
        res = tick_channel(ch)
        if res:
            results.append(res)
    return results
