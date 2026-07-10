#!/usr/bin/env python3
"""L5 runtime-adapter — 对上窄接口：invoke · capabilities · outbox · health。

架构真源：docs/05-arch/VC-V1-运行基座层与AG内部架构详设.md §2.3
上层（moderator / dispatcher）只调本模块，不得直写 bridge inbox 或 router 分支。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

from vcompany_paths import VC
_SCRIPTS = VC / "scripts"
_TOOLS = VC / "tools" / "chenfangzhu"
for _p in (_SCRIPTS, _TOOLS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from ag_bridge_config_lib import load_bridge_config  # noqa: E402
from l5_route_selector import load_capabilities, select_profile  # noqa: E402


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def capabilities() -> dict:
    """L5 窄接口 #2。"""
    return load_capabilities()


def outbox(task_id: str, *, member_id: str) -> dict | None:
    """L5 窄接口 #3。"""
    from ag_readiness_lib import data_root  # noqa: E402

    root = data_root(member_id)
    if not root:
        return None
    ob = root / "outbox" / f"{task_id}.json"
    if not ob.is_file():
        return None
    try:
        return json.loads(ob.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def health() -> dict:
    """L5 窄接口 #4。"""
    cfg = load_bridge_config()
    channels = list((cfg.get("channels") or {}).keys())
    return {
        "ok": True,
        "ts": _now(),
        "bridgeConfig": "data/ag-bridge-config.json",
        "channels": channels,
    }


def invoke(
    *,
    member_id: str,
    task: dict,
    persona: str = "",
    profile: str | None = None,
) -> dict:
    """L5 窄接口 #1 — 异步入队 + M0 同步执行 meeting turn。"""
    from bridge_enqueue import enqueue_member  # noqa: E402

    if profile:
        task = {**task, "requires": {**(task.get("requires") or {}), "profile": profile}}
    sel = select_profile(task, member_id=member_id)
    task_id = str(task.get("id") or task.get("taskId") or "")
    if not task_id:
        return {"ok": False, "error": "missing_task_id"}

    ttype = str(task.get("taskType") or "turn")
    extra = dict(task.get("extra") or {})
    for k in ("meetingId", "round", "speakerRef", "woId", "moderator", "secretary"):
        if task.get(k) is not None:
            extra[k] = task[k]
    extra["l5Invoke"] = True
    extra["profileId"] = sel.get("profileId")
    extra["memberId"] = member_id

    prompt = str(task.get("prompt") or "")
    try:
        enqueue_member(
            member_id,
            prompt,
            task_id=task_id,
            task_type=ttype,
            created_by=str(task.get("createdBy") or "l5_invoke"),
            extra=extra,
        )
    except ValueError as e:
        return {"ok": False, "error": str(e), "memberId": member_id, "taskId": task_id}

    exec_result: dict
    if sel.get("profileId") == "meeting":
        from bridge_meeting_lib import run_turn_chain  # noqa: E402

        exec_result = run_turn_chain(member_id, task_id)
    else:
        exec_result = {"ok": False, "error": f"profile_not_implemented_m0:{sel.get('profileId')}"}

    ob = outbox(task_id, member_id=member_id)
    outbox_ref = None
    if ob:
        from ag_readiness_lib import data_root  # noqa: E402

        root = data_root(member_id)
        if root:
            ob_path = root / "outbox" / f"{task_id}.json"
            try:
                outbox_ref = str(ob_path.relative_to(VC))
            except ValueError:
                outbox_ref = str(ob_path)

    return {
        "ok": bool(exec_result.get("ok")),
        "memberId": member_id,
        "taskId": task_id,
        "profileId": sel.get("profileId"),
        "outboxRef": outbox_ref,
        "route": exec_result.get("route"),
        "chain": exec_result.get("chain"),
        "usedFallback": exec_result.get("usedFallback"),
        "execution": exec_result,
    }
