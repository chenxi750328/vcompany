#!/usr/bin/env python3
"""OpenClaw session 健康检查与重置（总裁台 harvest 依赖 session jsonl 真源）。"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

OPENCLAW_HOME = Path("/root/.openclaw")


def session_store_path(agent_id: str) -> Path:
    return OPENCLAW_HOME / "agents" / agent_id / "sessions" / "sessions.json"


def check_agent_main_session(agent_id: str) -> dict:
    """检查 agent:<id:main 的 sessionFile 是否存在。"""
    agent_id = (agent_id or "").strip()
    sk = f"agent:{agent_id}:main"
    store_path = session_store_path(agent_id)
    if not store_path.is_file():
        return {
            "ok": False,
            "agentId": agent_id,
            "sessionKey": sk,
            "reason": "sessions_store_missing",
            "storePath": str(store_path),
        }
    try:
        store = json.loads(store_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return {
            "ok": False,
            "agentId": agent_id,
            "sessionKey": sk,
            "reason": "sessions_store_invalid",
            "error": str(e),
        }
    entry = store.get(sk) if isinstance(store, dict) else None
    if not isinstance(entry, dict):
        return {
            "ok": False,
            "agentId": agent_id,
            "sessionKey": sk,
            "reason": "main_session_absent",
        }
    session_file = str(entry.get("sessionFile") or "").strip()
    if not session_file:
        return {
            "ok": False,
            "agentId": agent_id,
            "sessionKey": sk,
            "reason": "session_file_unset",
        }
    path = Path(session_file)
    if not path.is_file():
        return {
            "ok": False,
            "agentId": agent_id,
            "sessionKey": sk,
            "reason": "session_file_missing",
            "sessionFile": session_file,
            "sessionId": entry.get("sessionId"),
        }
    return {
        "ok": True,
        "agentId": agent_id,
        "sessionKey": sk,
        "sessionFile": session_file,
        "sessionId": entry.get("sessionId"),
    }


def reset_agent_main_session(agent_id: str, *, reason: str = "") -> dict:
    """删除 agent:main 索引，下次投递会新建 session（修复 sessionFile 丢失）。"""
    agent_id = (agent_id or "").strip()
    sk = f"agent:{agent_id}:main"
    store_path = session_store_path(agent_id)
    if not store_path.is_file():
        return {"ok": True, "agentId": agent_id, "reset": False, "note": "no store"}
    store = json.loads(store_path.read_text(encoding="utf-8"))
    entry = store.pop(sk, None) if isinstance(store, dict) else None
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = store_path.with_suffix(f".bak-{ts}.json")
    shutil.copy2(store_path, backup)
    store_path.write_text(json.dumps(store, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "agentId": agent_id,
        "sessionKey": sk,
        "reset": True,
        "reason": reason or "manual_reset",
        "removedSessionId": (entry or {}).get("sessionId"),
        "removedSessionFile": (entry or {}).get("sessionFile"),
        "backup": str(backup),
    }
