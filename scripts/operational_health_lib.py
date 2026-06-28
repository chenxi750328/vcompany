#!/usr/bin/env python3
"""运营健康摘要 · 供 president_todos_lib.build_president_progress_brief 使用。"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

VC = Path(__file__).resolve().parents[1]


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _collect_recent_team_activity(*, within_hours: float = 24.0) -> dict:
    """近 N 小时团队活动信号（轻量：读 go-queue / health 快照）。"""
    signals: list[str] = []
    recent = False
    goq = _load_json(VC / "data" / "vp-go-queue.json")
    prog = goq.get("progress") or {}
    if prog.get("m0Progress"):
        signals.append(f"M0 {prog.get('m0Progress')}")
        recent = True
    if goq.get("queue"):
        active = [q for q in goq["queue"] if q.get("status") == "in_progress"]
        if active:
            signals.append(f"GO seq{active[0].get('seq')} {active[0].get('wo', '')}")
            recent = True
    health = _load_json(VC / "data" / "health-snapshot-latest.json")
    if health.get("ok"):
        signals.append("team-channel-health ok")
        recent = True
    return {"signals": signals, "recent": recent, "withinHours": within_hours}


def check_vp_brain_health() -> dict:
    """VP 小脑 / GO 队列 / M0 进度摘要。"""
    goq = _load_json(VC / "data" / "vp-go-queue.json")
    prog = goq.get("progress") or {}
    queue = goq.get("queue") or []
    next_item = next((q for q in queue if q.get("status") not in ("done",)), None)
    detail = {
        "woProgressStaleHours": 0.0,
        "m0Progress": prog.get("m0Progress") or "—",
        "m0Target": prog.get("m0Target") or "25/25 AG",
        "m0ProgressNote": prog.get("m0ProgressNote") or "",
        "goQueueNext": f"seq{next_item['seq']} {next_item.get('title', '')}" if next_item else "—",
        "goQueueOwner": next_item.get("owner") if next_item else "",
        "cerebellumRunning": None,
    }
    return {"ok": True, "detail": detail, "checkedAt": datetime.now(timezone.utc).isoformat()}
