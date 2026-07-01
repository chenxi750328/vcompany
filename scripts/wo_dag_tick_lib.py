#!/usr/bin/env python3
"""wo-dag 元素 · T1 判定 · defer verify · 读 dispatch 契约快照（不 import dispatcher）。"""
from __future__ import annotations

import json
from pathlib import Path

from vcompany_paths import VC


def _scheduler_snapshot_paths() -> tuple[Path, ...]:
    return (
        VC / "data/ops/scheduler-last-tick.json",
        VC / "data/ops/wo-agent-executor-last-tick.json",
    )


def _inbox_path_exists(rel_path: str | None) -> bool:
    if not rel_path:
        return False
    p = Path(rel_path)
    if not p.is_absolute():
        p = VC / p
    try:
        return p.is_file() and p.resolve().is_relative_to(VC.resolve())
    except (ValueError, OSError):
        return False


def dispatch_effective(ent: dict) -> bool:
    """读 state 内 dispatchResult 契约，判定 dispatch 是否有效。"""
    if not ent.get("dispatchTaskId"):
        return False
    dr = ent.get("dispatchResult") or {}
    if dr.get("ok"):
        return True
    return _inbox_path_exists(dr.get("path"))


def repair_dispatch_result(ent: dict) -> bool:
    if not ent.get("dispatchTaskId"):
        return False
    dr = ent.setdefault("dispatchResult", {})
    if dr.get("ok"):
        return False
    if _inbox_path_exists(dr.get("path")):
        dr["ok"] = True
        dr["repairedAt"] = "inbox_exists"
        if dr.get("primaryError") == "timed out":
            dr["spawnNote"] = "legacy spawn timeout; inbox is data-plane truth"
        return True
    return False


def node_exec_kind(node: dict) -> str:
    ek = (node.get("execKind") or "").strip()
    if ek:
        return ek
    nid = (node.get("id") or "").strip()
    if nid.startswith("gate_") or nid.startswith("gate-"):
        return "gate_shell"
    if (node.get("judge") or "") == "human-president":
        return "president"
    if node.get("notifyPresident"):
        return "president"
    return "vp_session"


def is_t1_dispatch_node(node: dict | None) -> bool:
    if not node:
        return False
    return bool((node.get("memberId") or "").strip()) and node_exec_kind(node) == "vp_session"


def node_dispatch_ent(state: dict, node_id: str) -> dict:
    return (state.get("nodes") or {}).get(node_id) or {}


def should_defer_verify_for_ag(
    *,
    node: dict | None,
    state: dict,
    node_id: str,
    run_status: dict,
) -> bool:
    if not is_t1_dispatch_node(node):
        return False
    ent = node_dispatch_ent(state, node_id)
    if not dispatch_effective(ent):
        return False
    rs = (run_status.get("status") or "").strip()
    if rs == "done":
        return False
    return rs in ("in_progress", "idle", "")


def load_agent_executor_snapshot() -> dict:
    for path in _scheduler_snapshot_paths():
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        ae = data.get("agentExecutor")
        if isinstance(ae, dict) and ae:
            return ae
        if path.name == "wo-agent-executor-last-tick.json" and data.get("woId"):
            return data
    return {}
