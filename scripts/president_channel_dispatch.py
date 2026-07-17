#!/usr/bin/env python3
"""总裁通道调度：列出可路由 agent 列表（读 president-channel-config.json + team-members.json）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
CFG = VC / "data/president-channel-config.json"
TEAM = VC / "data/team-members.json"
# Prefer checkoutDir scripts (18766 codeRoot) over primary /home/cx/vcompany/scripts.
# insert(0) 后插的在前：先 primary 再 checkout。
_SCRIPTS = Path(__file__).resolve().parent
_PRIMARY_SCRIPTS = VC / "scripts"
for _p in (_PRIMARY_SCRIPTS, _SCRIPTS):
    s = str(_p)
    if s in sys.path:
        sys.path.remove(s)
    sys.path.insert(0, s)
from operational_health_lib import enrich_agents_with_health  # noqa: E402
from president_dispatch_options_lib import enrich_agent  # noqa: E402


def list_routable_agents() -> list[dict]:
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    routes = cfg.get("routes", {})

    team_data = {"members": []}
    if TEAM.is_file():
        team_data = json.loads(TEAM.read_text(encoding="utf-8"))

    agents: list[dict] = []
    seen_ids: set[str] = set()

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
                    "subtitle": m.get("workRoleLabel", m.get("orgRole", "")),
                    "openclawAgentId": m.get("openclawAgentId", ""),
                    "channel": m.get("channel", ""),
                },
                routes,
            )
        )
        seen_ids.add(mid)

    return enrich_agents_with_health(agents)
