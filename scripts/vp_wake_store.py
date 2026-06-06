#!/usr/bin/env python3
"""VP wake 文件读写 — 小脑 / 总裁看板共用。"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

VC = Path("/home/cx/vcompany")
WAKE = VC / ".vp-brain-wake"
STEM = VC / "data" / ".vp-stem-state"
PLAN = VC / "DAILY-PLAN-TODAY.md"
_SCRIPTS = VC / "scripts"

WAKE_PRIORITY = {
    "gateway_down_escalate": 100,
    "president_order": 98,
    "tier0_p0": 95,
    "debate_tick": 80,
    "charter_inbox_synced": 70,
    "plan_newly_approved": 50,
    "daily_plan_approved": 50,
    "stem_docs_mtime_changed": 40,
}


def load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def wake_priority(wake: dict | None) -> int:
    if not wake:
        return 0
    return WAKE_PRIORITY.get(wake.get("reason") or "", 10)


IDE_STATUS = VC / "data" / "vp-wake-ide-status.json"
LOOP_SENTINEL_LOG = VC / "data" / ".vp-loop-sentinel.jsonl"
LOOP_SENTINEL = "AGENT_LOOP_WAKE_vp"


def _write_ide_status(payload: dict) -> None:
    """总裁/IDE 侧可读：小脑已写 wake，避免「窗口长时间空白」不知状态。"""
    debate = payload.get("debate") or {}
    pres = payload.get("president") or {}
    IDE_STATUS.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "ts": payload.get("ts"),
        "reason": payload.get("reason"),
        "waiting": "cursor_hook_inject",
        "hint": "在 agentfuture/vcompany 工作区开 Composer；首条会先出现短句唤醒，再 read .vp-brain-wake",
        "debate_id": debate.get("id"),
        "topic": (debate.get("topic") or "")[:200],
        "orderId": pres.get("orderId"),
    }
    IDE_STATUS.write_text(json.dumps(row, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def should_replace_wake(existing: dict | None, new_payload: dict) -> bool:
    if not existing:
        return True
    cur = existing.get("cursor") or {}
    if cur.get("consumed"):
        return True
    # 未消费总裁令不被低优先级互搏覆盖
    if existing.get("reason") == "president_order" and not cur.get("consumed"):
        if wake_priority(new_payload) < wake_priority(existing):
            return False
    return wake_priority(new_payload) >= wake_priority(existing)


def emit_loop_sentinel(payload: dict) -> None:
    """双轨唤醒：追加哨兵行供 vp-loop-bridge 打印 stdout（notify_on_output 命中 IDE）。"""
    cfg = load_json(VC / "data" / "vp-cerebellum-config.json") or {}
    loop_cfg = cfg.get("loop_wake") or {}
    if not loop_cfg.get("enabled", True):
        return
    debate = payload.get("debate") or {}
    pres = payload.get("president") or {}
    row = {
        "ts": payload.get("ts"),
        "reason": payload.get("reason"),
        "wakeFile": str(WAKE),
        "debate_id": debate.get("id"),
        "topic": (debate.get("topic") or "")[:200],
        "orderId": pres.get("orderId"),
        "prompt": (payload.get("wake_message") or "")[:500],
    }
    LOOP_SENTINEL_LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOOP_SENTINEL_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def write_wake(payload: dict, *, feishu: bool = True) -> None:
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    from vp_brain_prompts import format_wake_message  # noqa: E402

    existing = load_json(WAKE)
    if not should_replace_wake(existing, payload):
        return
    scope_path = VC / "data" / ".vp-cursor-hook-scope.json"
    scope = load_json(scope_path) if scope_path.is_file() else {}
    roots = scope.get("workspaceRoots") or ["/home/cx/agentfuture", "/home/cx/vcompany"]
    payload.setdefault("cursor", {})
    payload["cursor"]["targetWorkspaceRoots"] = roots
    cfg = load_json(VC / "data" / "vp-cerebellum-config.json") or {}
    debate_cfg = cfg.get("debate") or {}
    stale_min = int(debate_cfg.get("stale_unconsumed_min", 20))
    payload["cursor"]["consume_by"] = (
        datetime.now().astimezone() + timedelta(minutes=stale_min)
    ).isoformat()

    payload["wake_message"] = format_wake_message(
        payload,
        payload.get("stem"),
        plan_path=PLAN,
        scripts_dir=_SCRIPTS,
    )
    WAKE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_ide_status(payload)
    emit_loop_sentinel(payload)
    if feishu and payload.get("reason") == "debate_tick":
        cfg_path = VC / "data" / "vp-feishu-config.json"
        if cfg_path.is_file():
            try:
                fc = json.loads(cfg_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                fc = {}
            if fc.get("on_debate_wake"):
                subprocess.run(
                    [sys.executable, str(VC / "scripts" / "vp-feishu-push.py"), "wake"],
                    cwd=VC,
                    timeout=60,
                    capture_output=True,
                )
