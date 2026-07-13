#!/usr/bin/env python3
"""总裁通道调度：列出可路由 agent 列表（读 president-channel-config.json + team-members.json）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from vcompany_paths import data_root


def _d(name: str) -> Path:
    return data_root() / name


_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
from president_dispatch_options_lib import enrich_agent  # noqa: E402


def _load_roster_president_entries() -> dict[str, str]:
    """编制表总裁台入口文案 · 与 team-admin/roster 一致。"""
    roster = _d("projects/vcompany-v1/roster.json")
    if not roster.is_file():
        return {}
    try:
        data = json.loads(roster.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    out: dict[str, str] = {}
    for bucket in ("humans", "agents"):
        for m in data.get(bucket) or []:
            mid = str(m.get("memberId") or "").strip()
            entry = str(m.get("presidentEntry") or "").strip()
            if mid and entry:
                out[mid] = entry
    return out


def _agent_subtitle(member_id: str, *, route_sub: str = "", team_sub: str = "") -> str:
    roster = _load_roster_president_entries()
    if member_id in roster:
        return roster[member_id]
    return route_sub or team_sub or ""


def list_routable_agents() -> list[dict]:
    cfg_path = _d("president-channel-config.json")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    routes = cfg.get("routes", {})

    team_path = _d("team-members.json")
    team_data = {"members": []}
    if team_path.is_file():
        team_data = json.loads(team_path.read_text(encoding="utf-8"))

    agents: list[dict] = []
    seen_ids: set[str] = set()

    for member_id, route in routes.items():
        if not isinstance(route, dict):
            continue
        agent = {
            "memberId": member_id,
            "label": route.get("label", member_id),
            "kind": route.get("kind", "openclaw_agent"),
            "subtitle": _agent_subtitle(member_id, route_sub=str(route.get("subtitle") or "")),
            "openclawAgentId": route.get("openclawAgentId", ""),
        }
        agents.append(enrich_agent(agent, routes))
        seen_ids.add(member_id)

    for m in team_data.get("members", []):
        mid = m.get("memberId", "")
        if mid in seen_ids or not mid:
            continue
        agents.append(
            enrich_agent(
                {
                    "memberId": mid,
                    "label": m.get("displayName", mid),
                    "kind": "openclaw_agent" if m.get("memberType") == "ag" else "human",
                    "subtitle": _agent_subtitle(
                        mid,
                        team_sub=str(m.get("workRoleLabel") or m.get("orgRole") or ""),
                    ),
                    "openclawAgentId": m.get("openclawAgentId", ""),
                    "channel": m.get("channel", ""),
                },
                routes,
            )
        )
        seen_ids.add(mid)

    return agents
