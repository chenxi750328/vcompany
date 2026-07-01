#!/usr/bin/env python3
"""dispatcher.dispatch 门面（M0 · INV-1 唯一派发真源 · §6.5）。

纪律：凡派活（wo-dag / 总裁台 / VP）须先落 data/<ag>/inbox/，再可选 runtime spawn。
禁止 president_submit / VP 脚本绕过本模块直打 OpenClaw。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from vcompany_paths import VC  # noqa: E402

CFG = VC / "data" / "president-channel-config.json"

from ag_readiness_lib import check_openclaw_member_ready, data_root, member_row  # noqa: E402
from dispatch_inbox_lib import sanitize_task_id  # noqa: E402
from task_packet_lib import enrich_president_prompt  # noqa: E402


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat()


def _route_kind(member_id: str) -> tuple[str, dict]:
    cfg = json.loads(CFG.read_text(encoding="utf-8")) if CFG.is_file() else {}
    route = (cfg.get("routes") or {}).get(member_id) or {}
    kind = route.get("kind") or "openclaw_agent"
    return kind, route


def _write_inbox(
    member_id: str,
    *,
    task_id: str,
    prompt: str,
    source: str,
    task_type: str,
    extra: dict | None = None,
) -> Path:
    row = member_row(member_id) or {}
    root = data_root(member_id)
    if not root:
        raise ValueError(f"no_data_root:{member_id}")
    inbox = root / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "taskId": task_id,
        "kind": task_type,
        "memberId": member_id,
        "displayName": row.get("displayName") or member_id,
        "openclawAgentId": row.get("openclawAgentId") or "",
        "createdAt": _now(),
        "source": source,
        "dispatchPath": "dispatcher.dispatch",
        "prompt": prompt,
    }
    safe_id = sanitize_task_id(task_id)
    payload["taskId"] = safe_id
    if extra:
        payload.update(extra)
    out = inbox / f"{safe_id}.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def _president_issue_id(task_id: str) -> str:
    tid = (task_id or "").strip()
    if tid.startswith("president-chat-"):
        return tid
    safe = tid.replace("/", "-").replace("..", "")
    return f"president-chat-{safe}"


def _spawn_runtime(
    *,
    member_id: str,
    route: dict,
    prompt: str,
    task_id: str,
    backend_id: str = "",
    model_id: str = "",
) -> dict:
    from president_dispatch_options_lib import dispatch_options_for_member  # noqa: WPS433
    from president_console_lib import save_president_dispatch_prompt  # noqa: WPS433
    from scheduler_lib import (  # noqa: WPS433
        deliver_president_openclaw,
        normalize_openclaw_runtime_cfg,
        session_key_for_agent,
    )

    cfg_full = json.loads(CFG.read_text(encoding="utf-8")) if CFG.is_file() else {}
    cfg_oc = normalize_openclaw_runtime_cfg(cfg_full.get("openclaw") or {})
    cfg_oc["cursor_proxy"] = cfg_full.get("cursor_proxy") or {}
    agent_id = str(route.get("openclawAgentId") or (member_row(member_id) or {}).get("openclawAgentId") or "")
    opts = dispatch_options_for_member(member_id, route)
    backend = (backend_id or opts.get("defaults", {}).get("backendId") or "cursor_proxy").strip()
    model = (model_id or opts.get("defaults", {}).get("modelId") or "").strip()
    enriched = enrich_president_prompt(prompt, member_id=member_id)
    session_key = session_key_for_agent(agent_id)
    issue_id = _president_issue_id(task_id)
    save_president_dispatch_prompt(
        issue_id,
        member_id=member_id,
        agent_id=agent_id,
        user_text=prompt,
        enriched_prompt=enriched,
        session_key=session_key,
        backend=backend,
        model=model,
    )
    result = deliver_president_openclaw(
        agent_id=agent_id,
        member_id=member_id,
        prompt=enriched,
        openclaw_cfg=cfg_oc,
        issue_id=issue_id,
        async_mode=True,
        backend=backend,
        model=model,
    )
    result["backend"] = backend
    result["model"] = model or None
    return result


def dispatch_task(
    member_id: str,
    *,
    prompt: str,
    task_id: str,
    source: str = "wo-dag",
    task_type: str = "routine",
    wo_id: str | None = None,
    node_id: str | None = None,
    spawn_runtime: bool = True,
    backend_id: str = "",
    model_id: str = "",
    extra: dict | None = None,
) -> dict:
    """dispatcher.dispatch — 先 inbox（数据面），再 runtime-adapter（可选）。"""
    prompt = (prompt or "").strip()
    if not prompt:
        return {"ok": False, "error": "empty_prompt", "code": "preflight_fail"}

    kind, route = _route_kind(member_id)
    inbox_extra = dict(extra or {})
    if wo_id:
        inbox_extra["woId"] = wo_id
    if node_id:
        inbox_extra["nodeId"] = node_id

    if kind == "bridge_inbox":
        from bridge_enqueue import enqueue  # noqa: WPS433

        bridge_root = route.get("bridgeRoot") or ""
        if not bridge_root:
            return {"ok": False, "error": "missing_bridgeRoot", "code": "member_unreachable"}
        enq = enqueue(
            bridge_root,
            prompt=prompt,
            persona=(member_row(member_id) or {}).get("displayName") or member_id,
            task_type=route.get("defaultTaskType") or task_type,
            created_by=source,
        )
        path = enq.get("inboxPath") or enq.get("path")
        return {
            "ok": bool(enq.get("ok")),
            "route": "inbox-fallback",
            "taskId": task_id,
            "path": path,
            "primaryError": None if enq.get("ok") else enq.get("error"),
            "dispatch": enq,
        }

    ready = check_openclaw_member_ready(member_id, prompt=prompt)
    if not ready.get("ok"):
        return {
            "ok": False,
            "error": ready.get("reason") or "readiness_fail",
            "code": "member_unreachable",
            "readiness": ready,
        }

    try:
        inbox_path = _write_inbox(
            member_id,
            task_id=task_id,
            prompt=prompt,
            source=source,
            task_type=task_type,
            extra=inbox_extra,
        )
    except ValueError as e:
        return {"ok": False, "error": str(e), "code": "member_unreachable"}

    rel_path = str(inbox_path.relative_to(VC))
    base = {
        "ok": True,
        "route": "inbox-fallback",
        "taskId": task_id,
        "path": rel_path,
        "inboxPath": rel_path,
        "primaryError": None,
        "source": source,
    }

    if not spawn_runtime:
        base["note"] = "inbox only; runtime spawn skipped"
        return base

    spawn = _spawn_runtime(
        member_id=member_id,
        route=route,
        prompt=prompt,
        task_id=task_id,
        backend_id=backend_id,
        model_id=model_id,
    )
    if spawn.get("ok"):
        route_name = spawn.get("backend") or spawn.get("mode") or "openclaw"
        if route_name == "cursor_proxy" or spawn.get("mode") == "president_cursor_proxy":
            base["route"] = "cursor_proxy"
        else:
            base["route"] = "openclaw"
    else:
        base["spawnOk"] = False
        base["spawnError"] = spawn.get("error")
        err = str(spawn.get("error") or "")
        if "timeout" in err.lower():
            base["spawnCode"] = "dispatch_timeout"
        else:
            base["spawnCode"] = "member_unreachable"
        base["note"] = "inbox 已落盘；runtime spawn 失败，AG 可读 inbox 执行"

    base["dispatch"] = spawn
    base.update({k: spawn[k] for k in ("mode", "status", "responseText", "note") if k in spawn})
    return base


def main() -> int:
    ap = argparse.ArgumentParser(description="dispatcher.dispatch (INV-1)")
    ap.add_argument("--member", required=True)
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--task-id", required=True)
    ap.add_argument("--source", default="wo-dag")
    ap.add_argument("--task-type", default="routine")
    ap.add_argument("--wo-id", default="")
    ap.add_argument("--node-id", default="")
    ap.add_argument("--inbox-only", action="store_true", help="M0 简化：只写 inbox 不 spawn")
    ap.add_argument("--backend", default="")
    ap.add_argument("--model", default="")
    args = ap.parse_args()
    r = dispatch_task(
        args.member,
        prompt=args.prompt,
        task_id=args.task_id,
        source=args.source,
        task_type=args.task_type,
        wo_id=args.wo_id or None,
        node_id=args.node_id or None,
        spawn_runtime=not args.inbox_only,
        backend_id=args.backend,
        model_id=args.model,
    )
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
