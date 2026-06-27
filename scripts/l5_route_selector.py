#!/usr/bin/env python3
"""L5 route-selector — 读 runtime-capabilities，按任务需求匹配 profile（不按实现硬编码）。"""
from __future__ import annotations

import json
from pathlib import Path

VC = Path("/home/cx/vcompany")
CAPABILITIES = VC / "data" / "runtime-capabilities.json"


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def capabilities_path() -> Path:
    return CAPABILITIES


def load_capabilities() -> dict:
    return _load_json(CAPABILITIES)


def task_requires(task: dict) -> dict:
    """从 task 推导能力需求（M0：显式 requires 优先）。"""
    if isinstance(task.get("requires"), dict):
        return dict(task["requires"])
    ttype = str(task.get("taskType") or "routine")
    if ttype in ("turn", "meeting", "quad-sync"):
        return {"profile": "meeting", "onlyVia": "ide-gui-first"}
    if ttype in ("deep_review", "debate", "互搏", "interview", "role_interview"):
        return {"profile": "deep", "model": "opus"}
    return {"profile": "routine"}


def select_profile(task: dict, *, member_id: str = "") -> dict:
    """匹配 profile；返回 {profileId, model, chain, onlyVia, ...}。"""
    caps = load_capabilities()
    profiles = caps.get("profiles") or {}
    req = task_requires(task)
    pid = str(req.get("profile") or "routine")

    if pid == "meeting":
        row = profiles.get("meeting") or {}
        return {
            "profileId": "meeting",
            "onlyVia": row.get("onlyVia", "ide-gui-first"),
            "chain": list(row.get("chain") or ["ide-primary", "ide-auto", "cli-auto"]),
            "memberId": member_id,
        }
    if pid == "deep" or req.get("model") == "opus":
        row = profiles.get("deep") or {}
        return {
            "profileId": "deep",
            "model": row.get("model", "opus"),
            "onlyVia": row.get("onlyVia", "ide-gui"),
            "memberId": member_id,
        }
    row = profiles.get("routine") or {}
    return {
        "profileId": "routine",
        "models": row.get("models", ["grok"]),
        "via": row.get("via", "headless"),
        "memberId": member_id,
    }
