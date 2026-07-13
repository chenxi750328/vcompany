#!/usr/bin/env python3
"""总裁台 · 对话对象的后端/模型选项（下拉框真源）。"""
from __future__ import annotations

import json
from pathlib import Path

from vcompany_paths import VC, data_root

def _d(name: str) -> Path:
    """用户数据真源 · 跟 profile.dataRoot / VCOMPANY_DATA_ROOT，禁止绑 worktree VC/data。"""
    return data_root() / name


def _cfg_file() -> Path:
    return _d("president-channel-config.json")


def _team_file() -> Path:
    return _d("team-members.json")


def _bridge_cfg_file() -> Path:
    return _d("ag-bridge-config.json")


OPENCLAW = Path("/root/.openclaw/openclaw.json")

BACKENDS = (
    {"id": "cursor_proxy", "label": "Agent · Cursor Proxy 18793（同步回复·推荐）", "default": True},
    {"id": "openclaw_gateway", "label": "Agent · OpenClaw Gateway（异步）"},
    {"id": "openclaw_cli", "label": "Agent · OpenClaw CLI（可换模型）"},
    {"id": "ide_wake", "label": "Cursor IDE · wake（Sonnet/Opus 等仅 IDE 可选）"},
)

VP_MEMBER_IDS = frozenset({"human-vp-cursor", "human-vp", "human-vp-dual", "human-vp-ide"})

# 仅 Cursor IDE 订阅/GUI 可选（OpenClaw Gateway/CLI/proxy 不可用）
IDE_ONLY_MODELS = (
    {
        "id": "claude-4.6-sonnet-medium-thinking",
        "label": "Sonnet 4.6 thinking（仅 IDE）",
        "source": "ide_subscription",
        "backends": ["ide_wake"],
    },
    {
        "id": "opus",
        "label": "Opus（仅 IDE 订阅）",
        "source": "ide_subscription",
        "backends": ["ide_wake"],
    },
)

OPENCLAW_BACKENDS = frozenset({"openclaw_gateway", "openclaw_cli", "cursor_proxy"})

EXTRA_CURSOR_MODELS = (
    {"id": "cursor-local/auto", "label": "Auto（Cursor 路由）", "backends": ["openclaw_gateway", "openclaw_cli", "cursor_proxy"]},
    {"id": "cursor-local/composer-2.5-fast", "label": "Composer 2.5 Fast", "backends": ["openclaw_gateway", "openclaw_cli", "cursor_proxy"]},
    {"id": "cursor-local/composer-2.5", "label": "Composer 2.5", "backends": ["openclaw_gateway", "openclaw_cli", "cursor_proxy"]},
    {"id": "composer-2-fast", "label": "composer-2-fast（proxy 短名）", "backends": ["openclaw_gateway", "openclaw_cli", "cursor_proxy"]},
    {"id": "auto", "label": "auto（proxy 短名）", "backends": ["openclaw_gateway", "openclaw_cli", "cursor_proxy"]},
)


def _tag_openclaw_model(row: dict) -> dict:
    out = dict(row)
    out.setdefault("backends", ["openclaw_gateway", "openclaw_cli", "cursor_proxy"])
    return out


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _openclaw_agent_models(agent_id: str, *, member_id: str = "") -> list[dict]:
    cfg = _load_json(OPENCLAW)
    models: list[dict] = []
    seen: set[str] = set()
    for row in cfg.get("agents") or []:
        if not isinstance(row, dict) or row.get("id") != agent_id:
            continue
        m = row.get("model")
        if isinstance(m, str) and m:
            if m not in seen:
                models.append(_tag_openclaw_model({"id": m, "label": m, "source": "openclaw_primary"}))
                seen.add(m)
        elif isinstance(m, dict):
            primary = str(m.get("primary") or "").strip()
            if primary and primary not in seen:
                models.append(_tag_openclaw_model({"id": primary, "label": primary, "source": "openclaw_primary"}))
                seen.add(primary)
            for fb in m.get("fallbacks") or []:
                fid = str(fb or "").strip()
                if fid and fid not in seen:
                    models.append(_tag_openclaw_model({"id": fid, "label": fid, "source": "openclaw_fallback"}))
                    seen.add(fid)
        break
    for em in EXTRA_CURSOR_MODELS:
        if em["id"] not in seen:
            models.append(dict(em))
            seen.add(em["id"])
    if member_id in VP_MEMBER_IDS or agent_id == "vp-agent":
        for im in IDE_ONLY_MODELS:
            if im["id"] not in seen:
                models.append(dict(im))
                seen.add(im["id"])
    return models


def _member_row(member_id: str) -> dict:
    for m in _load_json(_team_file()).get("members") or []:
        if m.get("memberId") == member_id:
            return m
    return {}


def _profile_default_model(member_id: str) -> str:
    profiles_path = _d("agent-runtime-profiles.json")
    profiles_doc = _load_json(profiles_path)
    profiles = profiles_doc.get("profiles") or {}
    by_member = profiles_doc.get("byMember") or {}
    row = by_member.get(member_id) or {}
    pid = row.get("vcompanyPreferredProfile") or ""
    prof = profiles.get(pid) or {}
    cm = str(prof.get("cursorModel") or "").strip()
    if cm:
        return cm
    return ""


def _norms_model(member_id: str, openclaw_agent_id: str) -> str:
    rmap = _load_json(_d("projects/vcompany-v1/project-norms.json")).get("roleModelMap") or {}
    direct = rmap.get(member_id) or {}
    if isinstance(direct, dict) and direct.get("model"):
        return str(direct.get("model") or "")
    for _key, row in rmap.items():
        if isinstance(row, dict) and row.get("memberId") == member_id:
            return str(row.get("model") or "")
    row = rmap.get(openclaw_agent_id) or {}
    if isinstance(row, dict):
        return str(row.get("model") or "")
    return ""


def _bridge_slug(member_id: str, route: dict) -> str:
    root = str(route.get("bridgeRoot") or "").replace("\\", "/").strip("/")
    if root.startswith("data/"):
        return root.split("/", 1)[1]
    return member_id.removeprefix("ag-")


def _bridge_channel(member_id: str, route: dict) -> dict:
    slug = _bridge_slug(member_id, route)
    return (_load_json(_bridge_cfg_file()).get("channels") or {}).get(slug) or {}


def _bridge_dispatch_options(member_id: str, route: dict) -> tuple[list[dict], list[dict], str, str]:
    """IDE 桥 AG（思/柱/无）· 真源 data/ag-bridge-config.json。"""
    ch = _bridge_channel(member_id, route)
    label = str(ch.get("label") or route.get("label") or member_id)
    ide_type = str(ch.get("ideType") or "")

    if ide_type == "cursor-ide":
        backends = [{"id": "ide_wake", "label": f"Cursor IDE · 文件桥 · {label}", "default": True}]
        models = [dict(m) for m in IDE_ONLY_MODELS]
        primary = str(ch.get("meetingIdePrimaryModel") or "").strip()
        default_model = primary or models[0]["id"]
        if primary and not any(m["id"] == primary for m in models):
            models.insert(
                0,
                {
                    "id": primary,
                    "label": f"{primary}（桥 primary · 仅 IDE）",
                    "backends": ["ide_wake"],
                    "source": "bridge_primary",
                },
            )
            default_model = primary
        for m in models:
            m["isDefault"] = m["id"] == default_model
        return backends, models, "ide_wake", default_model

    backends = [{"id": "gemini_ide", "label": f"Gemini IDE · 文件桥 · {label}", "default": True}]
    models = [{"id": "gemini-workspace", "label": "Gemini IDE 工作区", "backends": ["gemini_ide"], "isDefault": True}]
    return backends, models, "gemini_ide", "gemini-workspace"


def dispatch_options_for_member(member_id: str, route: dict | None = None) -> dict:
    route = route or {}
    cfg = _load_json(_cfg_file())
    route = route or (cfg.get("routes") or {}).get(member_id) or {}
    kind = route.get("kind") or "openclaw_agent"
    openclaw_agent_id = str(route.get("openclawAgentId") or _member_row(member_id).get("openclawAgentId") or "")

    if kind in ("cursor_openclaw", "cursor_wake", "cursor_dual"):
        backends = [dict(b) for b in BACKENDS]
    elif kind == "openclaw_agent":
        backends = [dict(b) for b in BACKENDS if b["id"] != "ide_wake"]
    elif kind == "bridge_inbox":
        b_backends, b_models, default_backend, default_model = _bridge_dispatch_options(member_id, route)
        backends = b_backends
        models = b_models
        return {
            "memberId": member_id,
            "openclawAgentId": openclaw_agent_id,
            "routeKind": kind,
            "backends": backends,
            "models": models,
            "defaults": {
                "backendId": default_backend,
                "modelId": default_model,
            },
            "bridgeSlug": _bridge_slug(member_id, route),
            "workspaceFile": _bridge_channel(member_id, route).get("workspaceFile"),
        }
    else:
        backends = [dict(b) for b in BACKENDS if b["id"] == "openclaw_gateway"]

    models = _openclaw_agent_models(openclaw_agent_id, member_id=member_id) if openclaw_agent_id else [
        dict(m) for m in EXTRA_CURSOR_MODELS
    ]
    preferred = _profile_default_model(member_id) or _norms_model(member_id, openclaw_agent_id)
    default_model = preferred
    if not default_model and models:
        default_model = models[0]["id"]
    for m in models:
        m["isDefault"] = m["id"] == default_model

    default_backend = "cursor_proxy"
    if member_id in VP_MEMBER_IDS:
        default_backend = "cursor_proxy"
    elif member_id == "ag-chenzhenggu":
        default_backend = "openclaw_cli"

    return {
        "memberId": member_id,
        "openclawAgentId": openclaw_agent_id,
        "routeKind": kind,
        "backends": backends,
        "models": models,
        "defaults": {
            "backendId": default_backend,
            "modelId": default_model or "cursor-local/auto",
        },
    }


def enrich_agent(agent: dict, routes: dict) -> dict:
    mid = agent.get("memberId") or ""
    route = routes.get(mid) or {}
    opts = dispatch_options_for_member(mid, route)
    from ag_readiness_lib import check_openclaw_member_ready  # noqa: WPS433

    ready = check_openclaw_member_ready(mid)
    return {
        **agent,
        "openclawAgentId": opts.get("openclawAgentId") or agent.get("openclawAgentId"),
        "dispatchOptions": opts,
        "ready": bool(ready.get("ok")),
        "readyReason": "" if ready.get("ok") else str(ready.get("reason") or ""),
    }
