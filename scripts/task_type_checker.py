#!/usr/bin/env python3
"""TaskType Registry 泛化 Checker — AR-COMP-CHECKER-001。

纯函数，无副作用，可独立单测。
调用方：run-team-heartbeat-wo.py
真源：data/task-type-registry.json

verify(task_type_id, evidence, registry) -> {"passed": bool, "reason": str}
"""
from __future__ import annotations

import json
from pathlib import Path

VC = Path(__file__).resolve().parents[1]
REGISTRY_PATH = VC / "data" / "task-type-registry.json"


def load_registry(path: Path | None = None) -> dict:
    p = path or REGISTRY_PATH
    return json.loads(p.read_text(encoding="utf-8"))


def _get_task_type(task_type_id: str, registry: dict) -> dict | None:
    for tt in registry.get("taskTypes") or []:
        if tt.get("id") == task_type_id:
            return tt
    return None


# ─── Checker 实现（每种 type 一个函数）─────────────────────────────────────


def _check_outbox_file(evidence: dict, validate: dict) -> tuple[bool, str]:
    """bridge_ide_auto：验证 outbox 文件字段。"""
    status = evidence.get("status") or ""
    output = (evidence.get("output") or "").upper()
    route = (evidence.get("route") or "").lower()
    started = evidence.get("startedAt") or ""
    finished = evidence.get("finishedAt") or ""

    if validate.get("status") and status != validate["status"]:
        return False, f"status={status!r} expected={validate['status']!r}"

    if validate.get("output_contains"):
        if validate["output_contains"].upper() not in output:
            return False, f"output 未含 {validate['output_contains']!r}"

    if validate.get("route_contains"):
        if validate["route_contains"].lower() not in route:
            return False, f"route={route!r} 未含 {validate['route_contains']!r}"

    if validate.get("route_not_contains"):
        if validate["route_not_contains"].lower() in route:
            return False, f"route={route!r} 不得含 {validate['route_not_contains']!r}"

    if validate.get("start_ne_end"):
        if not started or not finished:
            return False, "startedAt 或 finishedAt 为空"
        if started == finished:
            return False, f"startedAt==finishedAt={started!r}，疑似脚本代写"

    return True, "ok"


def _check_response_text(evidence: dict, validate: dict) -> tuple[bool, str]:
    """openclaw_heartbeat：验证 LLM 返回文本。"""
    output = (evidence.get("output") or evidence.get("text") or "").upper()
    if validate.get("output_contains"):
        if validate["output_contains"].upper() not in output:
            return False, f"response 未含 {validate['output_contains']!r}"
    return True, "ok"


def _check_shell_exit(evidence: dict, validate: dict) -> tuple[bool, str]:
    """shell_probe：验证 exit code 和输出。"""
    exit_code = evidence.get("exitCode") if evidence.get("exitCode") is not None else evidence.get("exit_code")
    output = (evidence.get("output") or "").upper()

    expected_exit = validate.get("exit_code", 0)
    if exit_code != expected_exit:
        return False, f"exitCode={exit_code} expected={expected_exit}"

    if validate.get("output_contains"):
        if validate["output_contains"].upper() not in output:
            return False, f"output 未含 {validate['output_contains']!r}"

    return True, "ok"


def _check_skip(_evidence: dict, _validate: dict) -> tuple[bool, str]:
    """exempt：无条件通过。"""
    return True, "exempt"


_CHECKERS = {
    "outbox_file": _check_outbox_file,
    "response_text": _check_response_text,
    "shell_exit": _check_shell_exit,
    "skip": _check_skip,
}


# ─── 公开接口 ──────────────────────────────────────────────────────────────


def verify(
    task_type_id: str,
    evidence: dict,
    registry: dict | None = None,
) -> dict:
    """
    验证某 AG 的打卡 evidence 是否满足 taskType 的 completionCheck。

    Args:
        task_type_id: Registry 中的 taskType id（如 "bridge_ide_auto"）
        evidence: AG 产生的证据字典（outbox JSON / response 文本 / exit code 等）
        registry: 可选，传入已加载的 Registry；默认从文件加载

    Returns:
        {"passed": bool, "reason": str, "taskTypeId": str}
    """
    reg = registry if registry is not None else load_registry()
    tt = _get_task_type(task_type_id, reg)
    if tt is None:
        return {"passed": False, "reason": f"unknown taskType: {task_type_id!r}", "taskTypeId": task_type_id}

    check = tt.get("completionCheck") or {}
    check_type = check.get("type") or "skip"
    validate = check.get("validate") or {}

    checker_fn = _CHECKERS.get(check_type)
    if checker_fn is None:
        return {"passed": False, "reason": f"unsupported check type: {check_type!r}", "taskTypeId": task_type_id}

    passed, reason = checker_fn(evidence, validate)
    return {"passed": passed, "reason": reason, "taskTypeId": task_type_id, "checkType": check_type}


def verify_batch(
    items: list[dict],
    registry: dict | None = None,
) -> list[dict]:
    """批量验证，每项含 taskTypeId + evidence。"""
    reg = registry if registry is not None else load_registry()
    return [
        {**verify(item["taskTypeId"], item.get("evidence") or {}, reg), "memberId": item.get("memberId")}
        for item in items
    ]
