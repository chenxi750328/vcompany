#!/usr/bin/env python3
"""团队管理 · team-members.json CRUD + 同步到 tb-001-roster.json。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
TEAM = VC / "data" / "team-members.json"
ROSTER = VC / "dashboard" / "tb-001-roster.json"


def load_team() -> dict:
    if not TEAM.is_file():
        return {"members": [], "version": 1}
    return json.loads(TEAM.read_text(encoding="utf-8"))


def load_roles() -> dict:
    catalog = VC / "data" / "team-role-catalog.json"
    if catalog.is_file():
        return json.loads(catalog.read_text(encoding="utf-8"))
    return {"orgRoles": [], "departments": []}


def find_member(team: dict, member_id: str) -> dict | None:
    for m in team.get("members", []):
        if m.get("memberId") == member_id:
            return m
    return None


def add_member(member: dict) -> dict:
    team = load_team()
    mid = member.get("memberId", "")
    if not mid:
        return {"ok": False, "error": "missing memberId"}

    existing = find_member(team, mid)
    if existing:
        return {"ok": False, "error": f"member {mid} already exists"}

    member.setdefault("status", "active")
    team.setdefault("members", []).append(member)
    team["updatedAt"] = datetime.now().astimezone().isoformat()
    TEAM.write_text(json.dumps(team, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "member": member}


def update_member(member_id: str, fields: dict) -> dict:
    team = load_team()
    existing = find_member(team, member_id)
    if not existing:
        return {"ok": False, "error": f"member {member_id} not found"}
    existing.update(fields)
    team["updatedAt"] = datetime.now().astimezone().isoformat()
    TEAM.write_text(json.dumps(team, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "member": existing}


def remove_member(member_id: str) -> dict:
    team = load_team()
    members = team.get("members", [])
    new_members = [m for m in members if m.get("memberId") != member_id]
    if len(new_members) == len(members):
        return {"ok": False, "error": f"member {member_id} not found"}
    team["members"] = new_members
    team["updatedAt"] = datetime.now().astimezone().isoformat()
    TEAM.write_text(json.dumps(team, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True}


def sync_member_to_tb_roster(member_id: str) -> dict:
    """同步 team-members.json 中的成员到 tb-001-roster.json。"""
    team = load_team()
    member = find_member(team, member_id)
    if not member:
        return {"ok": False, "error": f"member {member_id} not found in team"}

    if ROSTER.is_file():
        roster = json.loads(ROSTER.read_text(encoding="utf-8"))
    else:
        roster = {"members": []}

    existing = None
    for i, m in enumerate(roster.get("members", [])):
        if m.get("memberId") == member_id:
            existing = i
            break

    roster_entry = {
        "memberId": member.get("memberId"),
        "displayName": member.get("displayName", member_id),
        "openclawAgentId": member.get("openclawAgentId", ""),
        "channel": member.get("channel", ""),
        "orgRole": member.get("orgRole", ""),
    }

    if existing is not None:
        roster["members"][existing] = roster_entry
    else:
        roster.setdefault("members", []).append(roster_entry)

    ROSTER.parent.mkdir(parents=True, exist_ok=True)
    ROSTER.write_text(json.dumps(roster, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True}
