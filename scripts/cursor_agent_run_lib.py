#!/usr/bin/env python3
"""WO DAG 推进 + Agent 回执 — AR-COMP-SCHEDULER-001（wo-dag）M0 实现。

Agent 写 cursor-agent-run-status.json；scheduler tick（wo-agent-executor-tick）读回执：
  need_human      → 标记 needs_wake（vp-console 写 wake）
  in_progress     → 只验 progress，不重复 wake
  done            → verify，过了才前移节点
  need_dag_change → dag-change-proposal
  idle            → auto_vp_m0（无认知 probe/judge）或 needs_wake
"""
from __future__ import annotations

import json
import shlex
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from vcompany_paths import VC
STATUS = VC / "data" / "cursor-agent-run-status.json"
CONTROL = VC / "data" / "cerebellum-control.json"
DAG_PROPOSAL = VC / "data" / "dag-change-proposal.json"
REGISTRY = VC / "data" / "agent-executor-registry.json"
STALL_QUEUE = VC / "data" / "agent-executor-president-queue.json"
EXEC_DIR = VC / "data" / "wo-agent-execution-state"
WO_DIR = VC / "data" / "work-orders"
ACTIVE = VC / "data" / "cursor-active-work-order.json"
LOG = VC / "data" / "cursor-agent-execution-log.jsonl"
SCHEDULER_TICK_SNAPSHOT = VC / "data/ops/wo-agent-executor-last-tick.json"

VALID_STATUS = frozenset(
    {"idle", "in_progress", "done", "need_human", "need_dag_change"}
)

def publish_scheduler_tick_snapshot(out: dict) -> None:
    snap = {**out, "publishedAt": _now(), "component": "AR-COMP-SCHEDULER-001"}
    _save(SCHEDULER_TICK_SNAPSHOT, snap)


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _load(p: Path) -> dict:
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _save(p: Path, d: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def append_log(*, kind: str, action: str, evidence: str = "", extra: dict | None = None) -> None:
    row = {
        "ts": _now(),
        "kind": kind,
        "action": action,
        "evidence": evidence,
        "by": "wo-agent-executor",
    }
    if extra:
        row.update(extra)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_registry() -> dict:
    return _load(REGISTRY)


def active_wo_id() -> str | None:
    reg = load_registry()
    wid = (reg.get("activeWoId") or "").strip()
    if wid:
        return wid
    active = _load(ACTIVE)
    return (active.get("woId") or "").strip() or None


def load_wo(wo_id: str) -> dict:
    p = WO_DIR / f"{wo_id}.json"
    return _load(p)


def execution_state_path(wo_id: str) -> Path:
    return EXEC_DIR / f"{wo_id}.json"


def load_execution_state(wo_id: str) -> dict:
    return _load(execution_state_path(wo_id))


def load_run_status() -> dict:
    return _load(STATUS)


def write_run_status(
    *,
    wo_id: str,
    node_id: str,
    status: str,
    message: str = "",
    by: str = "cursor-agent-session",
    extra: dict | None = None,
) -> dict:
    if status not in VALID_STATUS:
        raise ValueError(f"invalid status: {status}")
    row = {
        "schemaVersion": "cursor-agent-run-status-v1",
        "woId": wo_id,
        "nodeId": node_id,
        "status": status,
        "message": message,
        "updatedAt": _now(),
        "by": by,
    }
    if extra:
        row.update(extra)
    _save(STATUS, row)
    append_log(kind="agent_status", action=f"{status}:{node_id}", evidence=message[:200], extra={"woId": wo_id})
    return row


def clear_run_status() -> None:
    if STATUS.is_file():
        STATUS.unlink()


def is_cerebellum_paused() -> tuple[bool, str | None]:
    ctrl = _load(CONTROL)
    if not ctrl.get("paused"):
        return False, None
    until = ctrl.get("until")
    if until:
        try:
            if datetime.now().astimezone() >= datetime.fromisoformat(until):
                ctrl["paused"] = False
                ctrl["clearedAt"] = _now()
                ctrl["clearReason"] = "until_expired"
                _save(CONTROL, ctrl)
                return False, None
        except ValueError:
            pass
    return True, ctrl.get("reason") or "paused"


def runtime_dag(wo: dict, state: dict) -> list[dict]:
    override = state.get("runtimeDag")
    if isinstance(override, list) and override:
        return override
    wf = wo.get("workflow") or {}
    return list(wf.get("dag") or [])


def node_by_id(dag: list[dict], node_id: str) -> dict | None:
    for n in dag:
        if n.get("id") == node_id:
            return n
    return None


def deps_satisfied(node: dict, nodes_state: dict) -> bool:
    for dep in node.get("dependsOn") or []:
        st = (nodes_state.get(dep) or {}).get("status")
        if st != "done":
            return False
    return True


def first_runnable_node(dag: list[dict], nodes_state: dict) -> dict | None:
    for n in dag:
        nid = n.get("id")
        if not nid:
            continue
        st = (nodes_state.get(nid) or {}).get("status")
        if st == "done":
            continue
        if deps_satisfied(n, nodes_state):
            return n
    return None


def node_exec_kind(node: dict) -> str:
    from wo_dag_tick_lib import node_exec_kind as _sched_node_exec_kind  # noqa: WPS433

    return _sched_node_exec_kind(node)


def _needs_wake_after_advance(nxt: dict | None) -> bool:
    """advance 后：T1 dispatch 由下一 tick 派发，不 routine wake VP（§5 / C-02）。"""
    from wo_dag_tick_lib import is_t1_dispatch_node  # noqa: WPS433

    if not nxt:
        return False
    if is_t1_dispatch_node(nxt):
        return False
    ek = node_exec_kind(nxt)
    if ek in ("gate_shell", "subprocess_hint", "president_merge"):
        return False
    return ek in ("vp_session", "president")


def _run_shell(cmd: str, *, timeout: float) -> dict:
    if not cmd.strip():
        return {"ok": True, "skipped": True, "exitCode": 0}
    try:
        p = subprocess.run(cmd, cwd=VC, shell=True, capture_output=True, text=True, timeout=timeout)
        return {
            "ok": p.returncode == 0,
            "exitCode": p.returncode,
            "stdout": (p.stdout or "")[:500],
            "stderr": (p.stderr or "")[:500],
            "command": cmd,
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "exitCode": -1, "stderr": "timeout", "command": cmd}


def _finish_deterministic_node(
    *,
    wo: dict,
    state: dict,
    wo_id: str,
    current_id: str,
    current: dict,
    result: dict,
    step_evidence: dict | None = None,
) -> dict:
    v = run_verify(current)
    v["by"] = "wo-dag-scheduler"
    state["lastVerify"] = {**v, "at": _now(), "nodeId": current_id}
    if step_evidence:
        append_log(
            kind="gate_shell",
            action=f"step:{current_id}",
            evidence=json.dumps(step_evidence, ensure_ascii=False)[:200],
            extra={"woId": wo_id, "exitCode": step_evidence.get("exitCode")},
        )
    append_log(
        kind="verify",
        action=f"node:{current_id}",
        evidence=json.dumps({"ok": v.get("ok"), "exitCode": v.get("exitCode")}, ensure_ascii=False),
        extra={"woId": wo_id},
    )
    if v.get("ok"):
        _mark_node_done(state, current_id)
        _advance_state(wo, state)
        result.update({"nodeDone": current_id, "verify": v, "deterministic": True})
        result["currentNodeId"] = state.get("currentNodeId")
        if node_exec_kind(current) == "president_merge":
            _close_president_queue(wo_id=wo_id, node_id=current_id)
        if state.get("currentNodeId"):
            nxt = node_by_id(runtime_dag(wo, state), state["currentNodeId"])
            result["needs_wake"] = _needs_wake_after_advance(nxt)
            result["nextAction"] = (nxt or {}).get("action")
            result["hint"] = (nxt or {}).get("hint")
        else:
            result["completed"] = True
            result["needs_wake"] = False
    else:
        result.update({"verifyFailed": True, "verify": v, "needs_wake": False, "stalled": True})
        stall = state.setdefault("stall", {})
        stall.update({"active": True, "reason": f"verify_fail:{current_id}", "since": _now()})
        if current.get("notifyPresident") or node_exec_kind(current) in ("president", "president_merge"):
            _upsert_president_queue(
                wo_id=wo_id,
                node_id=current_id,
                reason=current.get("action") or f"verify_fail:{current_id}",
            )
            _sync_president_manifest()
    _save(execution_state_path(wo_id), state)
    return result


def try_tick_deterministic_node(
    *,
    wo: dict,
    state: dict,
    wo_id: str,
    current_id: str,
    current: dict,
    result: dict,
) -> dict | None:
    """gate_shell / subprocess_hint / president — tick 内确定性执行，不认聊天。"""
    ek = node_exec_kind(current)
    if ek == "president":
        stall = state.setdefault("stall", {})
        stall.update({"active": True, "reason": "await_president", "since": _now()})
        _upsert_president_queue(wo_id=wo_id, node_id=current_id, reason=current.get("action") or "president_action")
        result.update({
            "stalled": True,
            "needs_wake": False,
            "stallReason": "president",
            "nextAction": current.get("action"),
            "hint": current.get("hint"),
        })
        _save(execution_state_path(wo_id), state)
        return result
    if ek not in ("gate_shell", "subprocess_hint", "president_merge"):
        return None
    nodes = state.setdefault("nodes", {})
    ent = nodes.setdefault(current_id, {})
    if ent.get("status") == "pending":
        ent["status"] = "running"
        ent["startedAt"] = _now()
    step_evidence = None
    if ek == "subprocess_hint":
        hint = (current.get("hint") or "").strip()
        timeout = float((current.get("verify") or {}).get("timeoutSec") or 120)
        step_evidence = _run_shell(hint, timeout=timeout)
        if not step_evidence.get("ok"):
            state["lastVerify"] = {**step_evidence, "at": _now(), "nodeId": current_id, "phase": "hint"}
            result.update({"hintFailed": True, "verify": step_evidence, "needs_wake": False, "stalled": True})
            stall = state.setdefault("stall", {})
            stall.update({"active": True, "reason": f"hint_fail:{current_id}", "since": _now()})
            _save(execution_state_path(wo_id), state)
            return result
    return _finish_deterministic_node(
        wo=wo, state=state, wo_id=wo_id, current_id=current_id, current=current, result=result,
        step_evidence=step_evidence,
    )


def run_verify(node: dict) -> dict:
    verify = node.get("verify") or {}
    cmd = (verify.get("command") or "").strip()
    timeout_sec = float(verify.get("timeoutSec") or node.get("verifyTimeoutSec") or 30)
    if not cmd:
        base = {"ok": True, "skipped": True, "exitCode": 0}
    else:
        try:
            p = subprocess.run(
                cmd,
                cwd=VC,
                shell=True,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "exitCode": -1, "stderr": "timeout"}
        base = {
            "ok": p.returncode == 0,
            "exitCode": p.returncode,
            "stdout": (p.stdout or "")[:500],
            "stderr": (p.stderr or "")[:500],
            "command": cmd,
        }

    nid = (node.get("id") or "").strip()
    member_id = (node.get("memberId") or "").strip()
    if base.get("ok") and nid.startswith("probe_") and member_id:
        try:
            from m0_probe_auth_lib import load_probe, probe_auth_fail_reason  # noqa: WPS433

            slug_map = {
                "ag-gemini": "chenfangwu",
                "ag-main": "ag-main",
            }
            slug = slug_map.get(member_id, member_id.removeprefix("ag-"))
            evidence = VC / "data" / slug / "outbox" / "m0-probe.json"
            reason = probe_auth_fail_reason(load_probe(evidence), expected_member=member_id)
            if reason:
                base = {
                    **base,
                    "ok": False,
                    "probeAuthFail": reason,
                    "stderr": ((base.get("stderr") or "") + f" probe_auth:{reason}")[:500],
                }
        except Exception as e:
            base = {**base, "ok": False, "probeAuthFail": str(e)[:200]}
    return base


def _upsert_president_queue(*, wo_id: str, node_id: str, reason: str) -> None:
    q = _load(STALL_QUEUE)
    items = {x["id"]: x for x in q.get("items") or [] if x.get("id")}
    key = f"{wo_id}:{node_id}"
    items[key] = {
        "id": key,
        "woId": wo_id,
        "nodeId": node_id,
        "reason": reason,
        "status": "open",
        "updatedAt": _now(),
        "dashboard": "/dashboard/president-console.html",
    }
    q["items"] = list(items.values())
    q["updatedAt"] = _now()
    _save(STALL_QUEUE, q)


def _sync_president_manifest() -> None:
    sync_script = VC / "scripts" / "president_todos_sync_from_queue.py"
    if sync_script.is_file():
        subprocess.run([sys.executable, str(sync_script)], cwd=VC, check=False)


def _close_president_queue(*, wo_id: str, node_id: str) -> None:
    key = f"{wo_id}:{node_id}"
    q = _load(STALL_QUEUE)
    for item in q.get("items") or []:
        if item.get("id") == key:
            item["status"] = "closed"
            item["updatedAt"] = _now()
    q["updatedAt"] = _now()
    _save(STALL_QUEUE, q)
    sync_script = VC / "scripts" / "president_todos_sync_from_queue.py"
    if sync_script.is_file():
        subprocess.run([sys.executable, str(sync_script), "--close", key], cwd=VC, check=False)


def _apply_runtime_dag_patch(state: dict, proposal: dict) -> bool:
    scope = proposal.get("scope") or "runtime_only"
    if scope != "runtime_only":
        _upsert_president_queue(
            wo_id=state.get("woId", "?"),
            node_id=proposal.get("nodeId") or state.get("currentNodeId") or "?",
            reason=proposal.get("reason") or "dag_change_needs_president",
        )
        state.setdefault("stall", {})
        state["stall"].update({"active": True, "reason": "need_dag_change_president", "since": _now()})
        return False
    patch = proposal.get("runtimeDag")
    if isinstance(patch, list) and patch:
        state["runtimeDag"] = patch
        state["runtimeDagPatchedAt"] = _now()
        return True
    return False


def init_execution_state(wo_id: str, *, reset: bool = False) -> dict:
    wo = load_wo(wo_id)
    dag = runtime_dag(wo, {})
    nodes: dict[str, dict] = {}
    for n in dag:
        nid = n.get("id")
        if nid:
            nodes[nid] = {"status": "pending", "startedAt": None, "completedAt": None}
    first = first_runnable_node(dag, nodes)
    state = {
        "schemaVersion": "wo-agent-execution-v1",
        "woId": wo_id,
        "contractFrozen": True,
        "runtimeDag": None,
        "currentNodeId": first.get("id") if first else None,
        "nodes": nodes,
        "stall": {"active": False, "reason": None, "since": None},
        "lastVerify": {},
        "progressFingerprint": None,
        "progressStallSince": None,
        "completedAt": None,
        "startedAt": _now(),
        "updatedAt": _now(),
    }
    path = execution_state_path(wo_id)
    if reset or not path.is_file():
        _save(path, state)
    return state


def _fingerprint_verify(v: dict) -> str:
    return f"{v.get('ok')}:{v.get('exitCode')}"


def _mark_node_done(state: dict, node_id: str) -> None:
    nodes = state.setdefault("nodes", {})
    ent = nodes.setdefault(node_id, {})
    ent["status"] = "done"
    ent["completedAt"] = _now()


def _advance_state(wo: dict, state: dict) -> None:
    dag = runtime_dag(wo, state)
    nxt = first_runnable_node(dag, state.get("nodes") or {})
    state["currentNodeId"] = nxt.get("id") if nxt else None
    if not nxt:
        state["completedAt"] = _now()
        wo_path = WO_DIR / f"{state['woId']}.json"
        if wo_path.is_file():
            w = _load(wo_path)
            w["status"] = "done"
            w["updatedAt"] = _now()
            w["progressNote"] = f"agent-executor 全节点完成 {_now()[:16]}"
            _save(wo_path, w)


def _try_dispatch_member_node(
    *,
    wo_id: str,
    current_id: str,
    current: dict,
    state: dict,
    result: dict,
) -> dict | None:
    """vp_session + memberId → ag_dispatch（INV-1）；已派发则等待 AG，失败才 needs_wake VP。"""
    from wo_dag_tick_lib import (  # noqa: WPS433
        dispatch_effective,
        repair_dispatch_result,
    )

    member_id = (current.get("memberId") or "").strip()
    if not member_id or node_exec_kind(current) != "vp_session":
        return None

    nodes = state.setdefault("nodes", {})
    ent = nodes.setdefault(current_id, {})
    repair_dispatch_result(ent)

    if ent.get("dispatchTaskId") and dispatch_effective(ent):
        result.update({
            "waitingDispatch": True,
            "dispatchTaskId": ent.get("dispatchTaskId"),
            "needs_wake": False,
            "nextAction": current.get("action") or current_id,
            "hint": current.get("hint") or "",
            "memberId": member_id,
        })
        _save(execution_state_path(wo_id), state)
        return result

    if ent.get("dispatchTaskId") and not dispatch_effective(ent):
        ent.pop("dispatchTaskId", None)
        ent.pop("dispatchResult", None)

    from ag_dispatch import dispatch_task  # noqa: WPS433

    raw_task_id = f"wo-dag-{wo_id}-{current_id}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    action = (current.get("action") or "").strip()
    hint = (current.get("hint") or "").strip()
    prompt = f"【工单节点 {current_id}】{action}\n\n{hint}".strip()

    disp = dispatch_task(
        member_id,
        prompt=prompt,
        task_id=raw_task_id,
        source="wo-dag",
        task_type="routine",
        wo_id=wo_id,
        node_id=current_id,
        spawn_runtime=False,
    )

    if disp.get("ok"):
        task_id = disp.get("taskId") or raw_task_id
        ent["dispatchTaskId"] = task_id
        ent["dispatchAt"] = _now()
        ent["dispatchResult"] = {
            "ok": True,
            "route": disp.get("route"),
            "path": disp.get("path"),
            "primaryError": disp.get("primaryError"),
        }
        ent.pop("lastDispatchError", None)
    else:
        ent["lastDispatchError"] = disp.get("error") or disp.get("primaryError") or "dispatch_fail"
        ent["lastDispatchAt"] = _now()

    append_log(
        kind="dispatch",
        action=f"node:{current_id}",
        evidence=json.dumps(
            {"memberId": member_id, "taskId": disp.get("taskId") or raw_task_id, "ok": disp.get("ok")},
            ensure_ascii=False,
        )[:200],
        extra={"woId": wo_id},
    )

    if disp.get("ok"):
        result.update({
            "dispatched": True,
            "dispatch": disp,
            "waitingDispatch": True,
            "needs_wake": False,
            "nextAction": action,
            "hint": hint,
            "memberId": member_id,
        })
    else:
        result.update({
            "dispatchFailed": True,
            "dispatch": disp,
            "needs_wake": True,
            "nextAction": action or current_id,
            "hint": hint,
            "memberId": member_id,
        })
    _save(execution_state_path(wo_id), state)
    return result


def tick_agent_executor(*, stall_hours: float = 0.5) -> dict:
    paused, pause_reason = is_cerebellum_paused()
    if paused:
        return {"ok": True, "paused": True, "pauseReason": pause_reason, "needs_wake": False}

    wo_id = active_wo_id()
    if not wo_id:
        return {"ok": True, "skipped": True, "reason": "no_active_wo", "needs_wake": False}

    reg = load_registry()
    wo_cfg = (reg.get("workOrders") or {}).get(wo_id) or {}
    if reg.get("workOrders") and not wo_cfg.get("enabled", True):
        return {"ok": True, "skipped": True, "reason": "wo_disabled", "needs_wake": False}

    wo = load_wo(wo_id)
    if not wo:
        return {"ok": False, "error": f"wo_not_found:{wo_id}", "needs_wake": False}

    state = load_execution_state(wo_id)
    if not state:
        state = init_execution_state(wo_id)

    run_status = load_run_status()
    dag = runtime_dag(wo, state)
    current_id = state.get("currentNodeId")
    current = node_by_id(dag, current_id) if current_id else None
    result: dict[str, Any] = {
        "ok": True,
        "woId": wo_id,
        "currentNodeId": current_id,
        "needs_wake": False,
        "stalled": False,
        "agentStatus": run_status.get("status"),
    }

    # DAG 变更提案（来自 Agent 或独立文件）
    proposal = _load(DAG_PROPOSAL)
    if proposal.get("status") == "pending":
        applied = _apply_runtime_dag_patch(state, proposal)
        proposal["status"] = "applied" if applied else "president_review"
        proposal["resolvedAt"] = _now()
        _save(DAG_PROPOSAL, proposal)
        if not applied:
            result.update({"stalled": True, "needs_wake": False, "dagProposal": "president_review"})
            _save(execution_state_path(wo_id), state)
            return result
        dag = runtime_dag(wo, state)
        current_id = state.get("currentNodeId")
        current = node_by_id(dag, current_id) if current_id else None

    if state.get("completedAt"):
        result["completed"] = True
        _save(execution_state_path(wo_id), state)
        return result

    stall = state.setdefault("stall", {})
    if stall.get("active"):
        # STALL 中仅当 verify 已过或总裁解除才继续
        if current and run_status.get("status") == "in_progress":
            v = run_verify(current)
            if v.get("ok"):
                _mark_node_done(state, current_id)
                clear_run_status()
                stall.update({"active": False, "reason": None, "since": None})
                _advance_state(wo, state)
                result["recoveredFromStall"] = True
                result["currentNodeId"] = state.get("currentNodeId")
                if state.get("currentNodeId"):
                    nxt = node_by_id(runtime_dag(wo, state), state["currentNodeId"])
                    result["needs_wake"] = _needs_wake_after_advance(nxt)
                    result["nextAction"] = (nxt or {}).get("action")
                    result["hint"] = (nxt or {}).get("hint")
                else:
                    result["completed"] = True
                    result["needs_wake"] = False
            else:
                result.update({"stalled": True, "needs_wake": False})
                _save(execution_state_path(wo_id), state)
                return result
        else:
            sr = stall.get("reason") or ""
            rs = run_status.get("status")
            rs_matches = (not run_status.get("nodeId")) or run_status.get("nodeId") == current_id
            if rs == "need_human" and rs_matches:
                needs_wake = False
            elif "human-president" in sr or sr.startswith("M0.0 judge"):
                needs_wake = False
            else:
                needs_wake = not sr.startswith("M0.0总裁判")
            result.update({
                "stalled": True,
                "stallReason": sr,
                "needs_wake": needs_wake,
            })
            _save(execution_state_path(wo_id), state)
            return result

    if not current:
        _advance_state(wo, state)
        result["completed"] = bool(state.get("completedAt"))
        _save(execution_state_path(wo_id), state)
        return result

    rs = run_status.get("status")
    rs_node = run_status.get("nodeId")
    rs_matches = (not rs_node) or rs_node == current_id

    if rs == "need_human" and rs_matches:
        stall.update({"active": True, "reason": run_status.get("message") or "need_human", "since": _now()})
        _upsert_president_queue(
            wo_id=wo_id,
            node_id=current_id or "?",
            reason=run_status.get("message") or "need_human",
        )
        result.update({"stalled": True, "needs_wake": False, "stallReason": "need_human"})
        _save(execution_state_path(wo_id), state)
        return result

    if rs == "need_dag_change" and rs_matches:
        prop = {
            "schemaVersion": "dag-change-proposal-v1",
            "status": "pending",
            "woId": wo_id,
            "nodeId": current_id,
            "scope": run_status.get("scope") or "runtime_only",
            "reason": run_status.get("message") or "",
            "runtimeDag": run_status.get("runtimeDag"),
            "proposedAt": _now(),
            "by": run_status.get("by") or "cursor-agent-session",
        }
        _save(DAG_PROPOSAL, prop)
        if prop["scope"] != "runtime_only":
            stall.update({"active": True, "reason": "need_dag_change_president", "since": _now()})
            result.update({"stalled": True, "needs_wake": False})
        else:
            _apply_runtime_dag_patch(state, prop)
            clear_run_status()
            result["dagPatched"] = True
        _save(execution_state_path(wo_id), state)
        return result

    if rs == "in_progress" and rs_matches:
        from wo_dag_tick_lib import (  # noqa: WPS433
            dispatch_effective,
            is_t1_dispatch_node,
            node_dispatch_ent,
            repair_dispatch_result,
            should_defer_verify_for_ag,
        )

        if is_t1_dispatch_node(current):
            repair_dispatch_result(node_dispatch_ent(state, current_id or ""))

        if is_t1_dispatch_node(current) and not dispatch_effective(
            node_dispatch_ent(state, current_id or "")
        ):
            dispatched = _try_dispatch_member_node(
                wo_id=wo_id,
                current_id=current_id or "",
                current=current or {},
                state=state,
                result=result,
            )
            if dispatched is not None:
                return dispatched

        if should_defer_verify_for_ag(
            node=current, state=state, node_id=current_id or "", run_status=run_status,
        ):
            result.update({
                "waitingAgent": True,
                "waitingDispatch": True,
                "needs_wake": False,
                "memberId": (current or {}).get("memberId"),
                "nextAction": (current or {}).get("action"),
                "hint": (current or {}).get("hint"),
            })
            _save(execution_state_path(wo_id), state)
            return result
        v = run_verify(current)
        state["lastVerify"] = {**v, "at": _now(), "nodeId": current_id}
        fp = _fingerprint_verify(v)
        if v.get("ok"):
            _mark_node_done(state, current_id)
            clear_run_status()
            state["progressFingerprint"] = None
            state["progressStallSince"] = None
            _advance_state(wo, state)
            result.update({"nodeDone": current_id, "verify": v})
            result["currentNodeId"] = state.get("currentNodeId")
            if state.get("currentNodeId"):
                nxt = node_by_id(runtime_dag(wo, state), state["currentNodeId"])
                result["needs_wake"] = _needs_wake_after_advance(nxt)
                result["nextAction"] = (nxt or {}).get("action")
                result["hint"] = (nxt or {}).get("hint")
            else:
                result["completed"] = True
                result["needs_wake"] = False
        else:
            # Agent 说在干且未完成：不重复 wake，只跟踪 progress
            prev_fp = state.get("progressFingerprint")
            if prev_fp != fp:
                state["progressFingerprint"] = fp
                state["progressStallSince"] = _now()
            else:
                since = state.get("progressStallSince")
                if since:
                    try:
                        hrs = (
                            datetime.now().astimezone() - datetime.fromisoformat(since)
                        ).total_seconds() / 3600
                        if hrs >= stall_hours:
                            result["progressStallHours"] = round(hrs, 2)
                            result["needs_wake"] = True
                            result["wakeNote"] = "in_progress_no_verify_progress"
                    except ValueError:
                        pass
            result.update({"waitingAgent": True, "verify": v, "needs_wake": result.get("needs_wake", False)})
        _save(execution_state_path(wo_id), state)
        return result

    if rs == "done" and rs_matches:
        v = run_verify(current)
        state["lastVerify"] = {**v, "at": _now(), "nodeId": current_id}
        if v.get("ok"):
            _mark_node_done(state, current_id)
            clear_run_status()
            _advance_state(wo, state)
            result.update({"nodeDone": current_id, "verify": v})
            result["currentNodeId"] = state.get("currentNodeId")
            if state.get("currentNodeId"):
                nxt = node_by_id(runtime_dag(wo, state), state["currentNodeId"])
                result["needs_wake"] = _needs_wake_after_advance(nxt)
                result["nextAction"] = (nxt or {}).get("action")
                result["hint"] = (nxt or {}).get("hint")
            else:
                result["completed"] = True
                result["needs_wake"] = False
        else:
            # Agent 说 done 但 verify 不过 → 继续让 Agent 干
            write_run_status(
                wo_id=wo_id,
                node_id=current_id or "",
                status="in_progress",
                message="verify_failed_after_done",
                by="wo-agent-executor",
            )
            result.update({"needs_wake": True, "verifyFailed": True, "verify": v})
        _save(execution_state_path(wo_id), state)
        return result

    # 无回执 / idle → gate_shell 优先；否则 auto_vp_m0 或 needs_wake
    nodes = state.setdefault("nodes", {})
    ent = nodes.setdefault(current_id, {})
    if ent.get("status") == "pending":
        ent["status"] = "running"
        ent["startedAt"] = _now()

    if not rs or rs == "idle":
        det = try_tick_deterministic_node(
            wo=wo, state=state, wo_id=wo_id, current_id=current_id or "", current=current or {}, result=result,
        )
        if det is not None:
            return det

    auto_result = None
    try:
        from m0_vp_auto_execute_lib import try_auto_vp_m0_node  # noqa: WPS433

        auto_result = try_auto_vp_m0_node(current or {})
    except Exception:
        pass
    if auto_result and auto_result.get("ok"):
        write_run_status(
            wo_id=wo_id,
            node_id=current_id or "",
            status="done",
            message=auto_result.get("action") or "cerebellum_auto",
            by="wo-dag-scheduler",
        )
        append_log(
            kind="auto_vp_m0",
            action=f"done:{current_id}",
            evidence=json.dumps(auto_result, ensure_ascii=False)[:200],
            extra={"woId": wo_id},
        )
        v = run_verify(current)
        state["lastVerify"] = {**v, "at": _now(), "nodeId": current_id}
        if v.get("ok"):
            _mark_node_done(state, current_id)
            clear_run_status()
            _advance_state(wo, state)
            result.update({"autoVpM0": auto_result, "nodeDone": current_id, "verify": v})
            result["currentNodeId"] = state.get("currentNodeId")
            if state.get("currentNodeId"):
                nxt = node_by_id(runtime_dag(wo, state), state["currentNodeId"])
                result["needs_wake"] = _needs_wake_after_advance(nxt)
                result["nextAction"] = (nxt or {}).get("action")
                result["hint"] = (nxt or {}).get("hint")
            else:
                result["completed"] = True
                result["needs_wake"] = False
            _save(execution_state_path(wo_id), state)
            return result

    dispatched = _try_dispatch_member_node(
        wo_id=wo_id,
        current_id=current_id or "",
        current=current or {},
        state=state,
        result=result,
    )
    if dispatched is not None:
        return dispatched

    result["needs_wake"] = True
    result["nextAction"] = current.get("action") or current_id
    result["hint"] = current.get("hint") or ""
    if current.get("memberId"):
        result["memberId"] = current.get("memberId")
    _save(execution_state_path(wo_id), state)
    return result


def build_wake_instruction(tick: dict) -> str:
    wo_id = tick.get("woId") or "?"
    node = tick.get("currentNodeId") or "?"
    action = tick.get("nextAction") or tick.get("hint") or ""
    member = tick.get("memberId") or ""
    member_line = f" · 成员 {member}" if member else ""
    return (
        f"【Agent执行器·当前节点】工单 {wo_id} · 节点 {node}{member_line}\n"
        f"任务：{action}\n"
        f"开工：python3 scripts/cursor-agent-run-status.py in_progress {shlex.quote(node)} \"<简述>\"\n"
        f"要人工：python3 scripts/cursor-agent-run-status.py need_human {shlex.quote(node)} \"<原因>\"\n"
        f"做完：python3 scripts/cursor-agent-run-status.py done {shlex.quote(node)}\n"
        f"改运行DAG：python3 scripts/cursor-agent-run-status.py need_dag_change {shlex.quote(node)} \"<原因>\" --scope runtime_only\n"
        "小脑只认回执+verify，不认聊天。"
    )
