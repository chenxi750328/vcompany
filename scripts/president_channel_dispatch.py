#!/usr/bin/env python3
"""总裁通道调度：列出可路由 agent 列表（读 president-channel-config.json + team-members.json）。"""
from __future__ import annotations

import json
from pathlib import Path

VC = Path("/home/cx/vcompany")
CFG = VC / "data" / "president-channel-config.json"
TEAM = VC / "data" / "team-members.json"


def list_routable_agents() -> list[dict]:
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    routes = cfg.get("routes", {})

    team_data = {"members": []}
    if TEAM.is_file():
        team_data = json.loads(TEAM.read_text(encoding="utf-8"))

    agents: list[dict] = []
    seen_ids: set[str] = set()

    # Add routed agents from config
    for member_id, route in routes.items():
        if not isinstance(route, dict):
            continue
        agent = {
            "memberId": member_id,
            "label": route.get("label", member_id),
            "kind": route.get("kind", "openclaw_agent"),
            "subtitle": route.get("subtitle", ""),
            "openclawAgentId": route.get("openclawAgentId", ""),
        }
        agents.append(agent)
        seen_ids.add(member_id)

    # Add agents from team-members.json that aren't in config
    for m in team_data.get("members", []):
        mid = m.get("memberId", "")
        if mid in seen_ids or not mid:
            continue
        agents.append({
            "memberId": mid,
            "label": m.get("displayName", mid),
            "kind": "openclaw_agent" if m.get("memberType") == "ag" else "human",
            "subtitle": m.get("workRoleLabel", m.get("orgRole", "")),
            "openclawAgentId": m.get("openclawAgentId", ""),
            "channel": m.get("channel", ""),
        })
        seen_ids.add(mid)

    return agents
