#!/usr/bin/env python3
"""OpenClaw AG 就绪门禁 — 未注册/未落盘不得推总裁访谈或总裁台派发。"""
from __future__ import annotations

import json
from pathlib import Path

from vcompany_paths import VC, data_root as deploy_data_root

TEAM_MEMBERS = deploy_data_root() / "team-members.json"
ISSUE_BLOCK = deploy_data_root() / "issues/ISSUE-20260612-004.json"

INTERVIEW_MARKERS = ("十一问", "AG访谈", "interview-20")
MEMBER_ALIASES = {
    "human-vp-cursor": "human-vp",
    "human-vp-dual": "human-vp",
}


def _resolve_member_id(member_id: str) -> str:
    mid = (member_id or "").strip()
    return MEMBER_ALIASES.get(mid, mid)


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def member_row(member_id: str) -> dict | None:
    mid = _resolve_member_id(member_id)
    for m in _load_json(TEAM_MEMBERS).get("members") or []:
        if m.get("memberId") == mid:
            return m
    return None


def data_root(member_id: str) -> Path | None:
    mid = _resolve_member_id(member_id)
    # 特例：历史路径与 openclawAgentId 不一致
    legacy = {
        "ag-chenfangxian": "chenfangxian",
        "ag-chenfangduan": "chenfangduan",
        "ag-claude-agent": "ag-claude-agent",
        "ag-main": "ag-main",
    }
    slug = legacy.get(mid) or mid.removeprefix("ag-")
    base = deploy_data_root()
    by_slug = base / slug
    if (by_slug / "AGENTS.md").is_file():
        return by_slug
    row = member_row(mid)
    if not row:
        return by_slug if by_slug.is_dir() else None
    aid = str(row.get("openclawAgentId") or "").strip()
    if aid:
        by_aid = base / aid.replace("-ide", "")
        if (by_aid / "AGENTS.md").is_file():
            return by_aid
        return by_aid if by_aid.is_dir() else by_slug
    return by_slug if by_slug.is_dir() else None


def is_interview_prompt(text: str) -> bool:
    t = text or ""
    return any(m in t for m in INTERVIEW_MARKERS)


def _is_ide_bridge_ag(row: dict) -> bool:
    """IDE 桥 AG（陈方思/柱等）通过文件桥通信，不需要 OpenClaw 注册。"""
    aid = str(row.get("openclawAgentId") or "")
    channel = str(row.get("channel") or "")
    # vp-agent 走 OpenClaw Gateway；channel 含「Cursor IDE」但非文件桥
    if aid == "vp-agent" or str(row.get("memberId") or "") == "human-vp":
        return False
    return aid.endswith("-ide") or "文件桥" in channel


def check_openclaw_member_ready(member_id: str, *, prompt: str = "", refresh_registry: bool = False) -> dict:
    """返回 ok=True 仅当 agent 通道就绪（OpenClaw 或 IDE 桥）+ L1/outbox 存在。"""
    from scheduler_lib import load_registered_openclaw_agents  # noqa: E402

    resolved = _resolve_member_id(member_id)
    row = member_row(resolved)
    if not row:
        return {"ok": False, "reason": f"unknown_member:{member_id}"}

    intended = str(row.get("openclawAgentId") or "").strip()
    root = data_root(resolved)

    missing: list[str] = []
    is_vp_console = resolved == "human-vp"
    registered: set[str] = set()
    m0_trial = (VC / "data/.m0-runtime-bootstrapped").is_file()
    # IDE 桥 AG（陈方思/柱等）不走 OpenClaw，检查文件桥目录即可
    if _is_ide_bridge_ag(row):
        bridge_root = VC / "data" / intended.replace("-ide", "")
        if not bridge_root.is_dir():
            missing.append(f"missing:data/{intended.replace('-ide', '')}/")
    else:
        registered = load_registered_openclaw_agents(refresh=refresh_registry)
        if not intended:
            missing.append("team-members.openclawAgentId")
        elif intended not in registered:
            if m0_trial and root and (root / "outbox").is_dir():
                if is_vp_console or (root / "AGENTS.md").is_file():
                    pass  # M0 试用：目录齐即可派发（OpenClaw 注册仍 best-effort）
                else:
                    missing.append(f"openclaw_not_registered:{intended}")
            else:
                missing.append(f"openclaw_not_registered:{intended}")

    if root:
        if not is_vp_console and not (root / "AGENTS.md").is_file():
            missing.append(f"missing:{root.relative_to(VC)}/AGENTS.md")
        if not (root / "outbox").is_dir():
            missing.append(f"missing:{root.relative_to(VC)}/outbox/")
    else:
        missing.append("data_root")

    interview_blocked = False
    # ISSUE-004 仅约束 M1 自动批跑；M0 总裁台/VP 发令不挡（总裁 2026-06-18 裁定）

    ok = not missing and not interview_blocked
    is_bridge = _is_ide_bridge_ag(row)
    out = {
        "ok": ok,
        "memberId": member_id,
        "displayName": row.get("displayName") or member_id,
        "intendedAgentId": intended,
        "channel": "ide-bridge" if is_bridge else "openclaw",
        "registered": True if is_bridge else (intended in registered if intended else False),
        "missing": missing,
    }
    if interview_blocked:
        out["interviewBlocked"] = True
        out["issueId"] = "ISSUE-20260612-004"
        out["reason"] = "interview_cli_blocked:ISSUE-20260612-004"
    elif missing:
        out["reason"] = ";".join(missing)
    else:
        out["reason"] = "ready"
    return out


def president_dispatch_hint(check: dict) -> str:
    if check.get("ok"):
        return ""
    mid = check.get("memberId", "")
    if check.get("interviewBlocked"):
        return (
            f"{check.get('displayName')} 自动访谈批跑未就绪（M1）；"
            "M0 请用总裁台或 VP 发令人工访谈。"
        )
    missing = check.get("missing") or []
    if any("openclaw_not_registered" in m for m in missing):
        aid = check.get("intendedAgentId") or "?"
        return (
            f"{check.get('displayName')} 的 OpenClaw agent「{aid}」尚未注册（deployed=false），"
            "总裁台无法真实对话；请思/柱先完成 agent 注册与 Leligibility 后再推访谈。"
        )
    return f"{check.get('displayName')} 未就绪：{check.get('reason')}"
