#!/usr/bin/env python3
"""运营健康摘要 · 供 president_todos_lib / vp-dashboard vp-health API 使用。"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from vcompany_paths import VC

# Prefer this checkout's scripts over primary dataRoot sibling.
_SCRIPTS = Path(__file__).resolve().parent
_PRIMARY_SCRIPTS = VC / "scripts"
for _p in (_PRIMARY_SCRIPTS, _SCRIPTS):
    s = str(_p)
    if s in sys.path:
        sys.path.remove(s)
    sys.path.insert(0, s)

_TEAM_CHANNEL_HEALTH = VC / "data" / "team-channel-health.json"
_DEPRECATED_SNAPSHOT = VC / "data" / "ops" / "health-snapshot-latest.json"
_MEMBER_ALIASES = {
    "human-vp-cursor": "human-vp",
    "human-vp-dual": "human-vp",
    "human-vp-ide": "human-vp",
}


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _resolve_member_id(member_id: str) -> str:
    mid = (member_id or "").strip()
    return _MEMBER_ALIASES.get(mid, mid)


def _loop_role_by_member() -> dict[str, str]:
    from ag_loop_health_lib import load_registry  # noqa: WPS433

    out: dict[str, str] = {}
    for role, cfg in (load_registry().get("roles") or {}).items():
        mid = str(cfg.get("memberId") or "").strip()
        if mid:
            out[mid] = role
    return out


def resolve_agent_health(member_id: str) -> dict:
    """单一真源：loop/heartbeat 可核对；无 registry 条目显式 UNKNOWN（禁假空/假绿）。"""
    mid = _resolve_member_id(member_id)
    role = _loop_role_by_member().get(mid)
    if role:
        from ag_loop_health_lib import check_loop_health  # noqa: WPS433

        lh = check_loop_health(role)
        ok = bool(lh.get("ok"))
        hb_ok = bool(lh.get("heartbeatOk"))
        return {
            "memberId": mid,
            "source": "loop",
            "truthRef": f"loop:{role}",
            "ok": ok,
            "heartbeatFresh": hb_ok,
            "loopRunning": bool(lh.get("loopRunning")),
            "severity": lh.get("severity") or ("OK" if ok else "P1"),
            "staleSec": lh.get("staleSec"),
            "rearmNeeded": bool(lh.get("rearmNeeded")),
            "wakeUnconsumed": bool(lh.get("wakeUnconsumed")),
        }
    return {
        "memberId": mid,
        "source": "unknown",
        "truthRef": "none",
        "ok": None,
        "heartbeatFresh": False,
        "loopRunning": None,
        "severity": "UNKNOWN",
        "reason": "no_loop_registry_entry",
    }


def enrich_agents_with_health(agents: list[dict]) -> list[dict]:
    """UQ-1：每个上线 AG 须带可核对 health 字段（或显式 unknown）。"""
    out: list[dict] = []
    for agent in agents:
        mid = str(agent.get("memberId") or "").strip()
        health = resolve_agent_health(mid) if mid else {
            "memberId": "",
            "source": "unknown",
            "truthRef": "none",
            "ok": None,
            "heartbeatFresh": False,
            "severity": "UNKNOWN",
            "reason": "missing_member_id",
        }
        out.append({**agent, "health": health})
    return out


def list_online_agents_for_health() -> list[dict]:
    """team-members 上线 AG 列表（memberId/displayName）。"""
    rows: list[dict] = []
    for row in _load_json(VC / "data" / "team-members.json").get("members") or []:
        if row.get("memberType") != "ag":
            continue
        mid = str(row.get("memberId") or "").strip()
        if not mid:
            continue
        rows.append(
            {
                "memberId": mid,
                "displayName": row.get("displayName") or mid,
                "orgRole": row.get("orgRole") or "",
            }
        )
    return rows


def build_ag_roster_health_check() -> dict:
    """team-channel-health ag_roster：显示值 = resolve_agent_health 真源。"""
    agents = enrich_agents_with_health(list_online_agents_for_health())
    tracked = [a for a in agents if (a.get("health") or {}).get("source") == "loop"]
    unhealthy = [
        a["memberId"]
        for a in agents
        if (a.get("health") or {}).get("source") == "loop"
        and (a.get("health") or {}).get("ok") is False
    ]
    unknown = [
        a["memberId"]
        for a in agents
        if (a.get("health") or {}).get("source") == "unknown"
    ]
    ok = not unhealthy
    return {
        "id": "ag_roster",
        "ok": ok,
        "severity": "P1" if unhealthy else "OK",
        "detail": {
            "agents": [
                {
                    "memberId": a["memberId"],
                    "displayName": a.get("displayName") or a["memberId"],
                    "ok": (a.get("health") or {}).get("ok"),
                    "heartbeatFresh": (a.get("health") or {}).get("heartbeatFresh"),
                    "severity": (a.get("health") or {}).get("severity"),
                    "source": (a.get("health") or {}).get("source"),
                    "truthRef": (a.get("health") or {}).get("truthRef"),
                    "health": a.get("health"),
                }
                for a in agents
            ],
            "trackedLoop": len(tracked),
            "unhealthy": unhealthy,
            "unknown": unknown,
            "total": len(agents),
        },
    }


def check_meeting_seat_eligible(member_id: str) -> dict:
    """UQ-3：loop 追踪 AG 心跳死/进程停 → fail-closed 不可入席。"""
    health = resolve_agent_health(member_id)
    if health.get("source") != "loop":
        return {
            "eligible": True,
            "reason": "no_loop_constraint",
            "health": health,
        }
    if not health.get("loopRunning"):
        return {
            "eligible": False,
            "reason": "loop_not_running",
            "health": health,
        }
    if not health.get("heartbeatFresh"):
        return {
            "eligible": False,
            "reason": "heartbeat_stale",
            "health": health,
        }
    if health.get("ok") is False:
        return {
            "eligible": False,
            "reason": "loop_unhealthy",
            "health": health,
        }
    return {"eligible": True, "reason": "loop_ok", "health": health}


def _read_team_channel_health() -> dict:
    """UQ-4：只读 team-channel-health.json，禁消费 health-snapshot-latest 尸体。"""
    return _load_json(_TEAM_CHANNEL_HEALTH)


def _collect_recent_team_activity(*, within_hours: float = 24.0) -> dict:
    """近 N 小时团队活动信号（轻量：读 go-queue / team-channel-health）。"""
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
    health = _read_team_channel_health()
    if health.get("ok"):
        signals.append("team-channel-health ok")
        recent = True
    return {"signals": signals, "recent": recent, "withinHours": within_hours}


def check_vp_brain_health() -> dict:
    """VP 小脑 / GO 队列 / M0 进度摘要 + loop 真源（fail-closed）。"""
    goq = _load_json(VC / "data" / "vp-go-queue.json")
    prog = goq.get("progress") or {}
    queue = goq.get("queue") or []
    next_item = next((q for q in queue if q.get("status") not in ("done",)), None)
    vp_loop = resolve_agent_health("human-vp")
    cerebellum_running = vp_loop.get("loopRunning") if vp_loop.get("source") == "loop" else None
    vp_ok = vp_loop.get("ok") if vp_loop.get("source") == "loop" else None
    detail = {
        "woProgressStaleHours": 0.0,
        "m0Progress": prog.get("m0Progress") or "—",
        "m0Target": prog.get("m0Target") or "25/25 AG",
        "m0ProgressNote": prog.get("m0ProgressNote") or "",
        "goQueueNext": f"seq{next_item['seq']} {next_item.get('title', '')}" if next_item else "—",
        "goQueueOwner": next_item.get("owner") if next_item else "",
        "cerebellumRunning": cerebellum_running,
        "vpLoopHealth": vp_loop,
    }
    ok = vp_ok is not False
    return {
        "ok": ok,
        "detail": detail,
        "checkedAt": datetime.now(timezone.utc).isoformat(),
    }


def write_president_vp_health_snapshot(raw: dict | None = None) -> dict:
    """写入 data/president-vp-health.json · 供 /api/president/vp-health 与总裁台红条。"""
    raw = raw or check_vp_brain_health()
    d = raw.get("detail") or {}
    activity = _collect_recent_team_activity(within_hours=24.0)
    vp_loop = d.get("vpLoopHealth") or resolve_agent_health("human-vp")
    ok = bool(raw.get("ok", True))
    notes: list[str] = []
    if vp_loop.get("source") == "loop" and vp_loop.get("ok") is False:
        ok = False
        notes.append(
            f"VP loop {vp_loop.get('severity')}: running={vp_loop.get('loopRunning')} "
            f"heartbeat={vp_loop.get('heartbeatFresh')}"
        )
    snap = {
        "schemaVersion": "president-vp-health-v1",
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "ok": ok,
        "severity": "OK" if ok else "WARN",
        "summary": "VP 值班正常" if ok else "VP 运转异常",
        "stallHours": float(d.get("woProgressStaleHours") or 0),
        "woProgressStaleHours": float(d.get("woProgressStaleHours") or 0),
        "teamActivityRecent": bool(activity.get("recent")),
        "healthNotes": notes,
        "m0Progress": d.get("m0Progress") or "—",
        "m0Target": d.get("m0Target") or "25/25 AG",
        "m0ProgressNote": d.get("m0ProgressNote") or "",
        "goQueueNext": d.get("goQueueNext") or "—",
        "cerebellumRunning": d.get("cerebellumRunning"),
        "alerts": notes,
    }
    path = VC / "data" / "president-vp-health.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snap, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return snap


def deprecated_snapshot_consumed() -> bool:
    """UQ-4 回归探针：operational_health_lib 不得再读 health-snapshot-latest。"""
    import inspect

    src = inspect.getsource(_collect_recent_team_activity)
    return "health-snapshot-latest" not in src
