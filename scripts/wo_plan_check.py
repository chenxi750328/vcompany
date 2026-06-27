#!/usr/bin/env python3
"""工单 plan 门禁：spawn 计划用 effortSpawnMinutes；总裁人工用 effortMinutes；禁止用日历天排 AG。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
WO_DIR = VC / "data" / "work-orders"

ACTIVE_WO = frozenset(
    {"open", "in_progress", "in_review", "rework", "blocked", "locked", "scheduled"}
)
TASK_ACTIVE = frozenset({"open", "in_progress", "blocked", "scheduled", "pending_dev"})
HUMAN_OWNER_PREFIX = ("human-",)


def _owner_id(wo: dict) -> str:
    return str((wo.get("owner") or {}).get("memberId") or "")


def _is_human_owner(wo: dict) -> bool:
    oid = _owner_id(wo)
    return oid.startswith(HUMAN_OWNER_PREFIX) and oid != "human-vp"


def _milestone_effort(m: dict) -> bool:
    return bool(m.get("effortSpawnMinutes") or m.get("effortMinutes") or m.get("humanEffortMinutes"))


def _check_milestones(path: str, items: list, errors: list) -> None:
    for t in items or []:
        if not isinstance(t, dict):
            continue
        st = (t.get("status") or "").lower()
        if st in TASK_ACTIVE and not _milestone_effort(t):
            errors.append(
                f"{path}: milestone {t.get('id','?')} status={st} 缺 effortSpawnMinutes/effortMinutes"
            )
        if st in TASK_ACTIVE and t.get("dueAt") and not _milestone_effort(t):
            errors.append(f"{path}: milestone {t.get('id','?')} 仅用 dueAt 无 spawn/人工分钟")


def check_wo(path: Path) -> list[str]:
    errors: list[str] = []
    try:
        w = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return [f"{path.name}: JSON 解析失败 {e}"]

    wid = w.get("id") or path.stem
    status = (w.get("status") or "").lower()
    plan = w.get("plan") or {}
    owner = _owner_id(w)

    if status in ACTIVE_WO:
        if status in ("blocked", "locked") and not (
            w.get("blockReason") or w.get("blockedBy") or w.get("blocker")
        ):
            errors.append(f"{wid}: blocked/locked 须写 blockReason/blockedBy/blocker")

        if _is_human_owner(w):
            if not (plan.get("humanEffortMinutes") or plan.get("effortMinutes")):
                errors.append(f"{wid}: 总裁/人工工单缺 plan.humanEffortMinutes 或 effortMinutes")
        elif owner.startswith("ag-") or owner == "human-vp":
            if plan.get("effortSpawnMinutes") is None:
                errors.append(f"{wid}: AG/VP spawn 工单缺 plan.effortSpawnMinutes")

    if isinstance(plan, dict):
        for key in ("milestones", "tasks"):
            _check_milestones(wid, plan.get(key), errors)
    for key in ("tasks", "tracks", "phases"):
        _check_milestones(wid, w.get(key), errors)

    if status in ACTIVE_WO and not w.get("templateRef"):
        errors.append(f"{wid}: 缺 templateRef")

    return errors


def main() -> int:
    paths = sorted(WO_DIR.glob("WO-*.json"))
    all_err: list[str] = []
    for p in paths:
        all_err.extend(check_wo(p))
    if all_err:
        print("wo_plan_check FAIL:", file=sys.stderr)
        for e in all_err:
            print(f"  - {e}", file=sys.stderr)
        return 1
    print(f"wo_plan_check OK ({len(paths)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
