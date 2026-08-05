#!/usr/bin/env python3
"""WO ↔ release plan 绑定 · 推断、lint、刷新（经 release-plan-active 指针）。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from vcompany_paths import VC

ACTIVE_POINTER_PATH = VC / "data/ops/release-plan-active-v1.json"
SLICE_REGISTRY = VC / "data/ops/m0-branch-ft-sr-registry-v1.json"

_active_pointer_cache: dict[str, Any] | None | bool = False
_plan_cache: dict[str, Any] | None = None


def clear_active_pointer_cache() -> None:
    """测试/热重载用：清空指针与 plan 懒加载缓存。"""
    global _active_pointer_cache, _plan_cache
    _active_pointer_cache = False
    _plan_cache = None


def load_active_pointer() -> dict[str, Any] | None:
    global _active_pointer_cache
    if _active_pointer_cache is not False:
        return _active_pointer_cache if isinstance(_active_pointer_cache, dict) else None
    if not ACTIVE_POINTER_PATH.is_file():
        _active_pointer_cache = None
        return None
    _active_pointer_cache = json.loads(ACTIVE_POINTER_PATH.read_text(encoding="utf-8"))
    return _active_pointer_cache


def resolve_plan_path(pointer: dict[str, Any] | None = None) -> Path | None:
    ptr = pointer if pointer is not None else load_active_pointer()
    if not ptr:
        return None
    plan_path = (ptr.get("planPath") or "").strip()
    if not plan_path:
        return None
    return VC / plan_path


def _get_build_re(pointer: dict[str, Any] | None = None) -> re.Pattern[str] | None:
    ptr = pointer if pointer is not None else load_active_pointer()
    if not ptr:
        return None
    pattern = (ptr.get("buildPattern") or "").strip()
    if not pattern:
        return None
    return re.compile(pattern)


def _get_allowed_milestones(pointer: dict[str, Any] | None = None) -> frozenset[str] | None:
    ptr = pointer if pointer is not None else load_active_pointer()
    if not ptr:
        return None
    vals = ptr.get("allowedMilestoneValues")
    if not vals:
        return None
    return frozenset(str(v) for v in vals)
VALID_DELIVERY_CLASS = frozenset(
    {
        "standalone",
        "integration-coupled",
        "milestone-batch",
        "pre-c10-material",
        "infra-cross-cut",
        "backlog",
    }
)

# 显式映射（优先于 slice 推断）；未列出的 WO 走 registry/gitStrategy
WO_OVERRIDES: dict[str, dict[str, Any]] = {
    "WO-CORE-05": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-REQ-TR1-ANALYSIS": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-DESIGN-TR1-ARCH": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-MGMT-TR1-PREP": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-REQ-VC-ANALYSIS": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-REQ-VC-DECOMPOSE": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-INTERVIEW-02": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-INTERVIEW-03": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-SKILL-BASELINE-01": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-SKILL-BASELINE-02": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-DEV-AG-REGISTER-01": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-MGMT-ROSTER-L1-01": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-MGMT-M0-ROSTER-01": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-DEV-INTERVIEW-CLI-001": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-DESIGN-FLOWTEST-001": {
        "targetBuild": "V1R100C10B04",
        "deliveryClass": "pre-c10-material",
        "deliveryMilestone": "pre-C10",
    },
    "WO-DEV-PRESIDENT-JOURNAL-01": {
        "targetBuild": "V1R100C10B05",
        "deliveryClass": "standalone",
        "deliveryMilestone": "C10",
        "sliceId": "ft-exec-03-president-ui",
        "note": "TR1 期交付；B05 切片联调收口",
    },
    "WO-DEV-M0-INTEGRATION-PJR-01": {
        "targetBuild": "V1R100C10B05",
        "deliveryClass": "standalone",
        "deliveryMilestone": "C10",
        "sliceId": "ft-exec-03-president-ui",
    },
    "WO-DEV-PRESIDENT-DISPATCH-01": {
        "targetBuild": "V1R100C10B05",
        "deliveryClass": "standalone",
        "deliveryMilestone": "C10",
        "sliceId": "ft-exec-03-president-ui",
    },
    "WO-DEV-M0-GOV-CONSOLE-01": {
        "targetBuild": "V1R100C10B08",
        "deliveryClass": "standalone",
        "deliveryMilestone": "C10",
        "sliceId": "ft-exec-01-president-chat",
        "note": "gov-console 主 build B08；含 ft-exec-03 余量",
    },
    "WO-DEV-M0-DASHBOARD-01": {
        "targetBuild": "V1R100C10B10",
        "deliveryClass": "standalone",
        "deliveryMilestone": "C10",
        "sliceId": "ft-dash-01-wo",
    },
    "WO-DEV-M0-WO-DAG-01": {
        "targetBuild": "V1R100C10B07",
        "deliveryClass": "integration-coupled",
        "deliveryMilestone": "C10",
        "sliceId": "ft-dag-01-tick",
    },
    "WO-DEV-M0-TRIGGER-01": {
        "targetBuild": "V1R100C10B11",
        "deliveryClass": "integration-coupled",
        "deliveryMilestone": "C10",
        "sliceId": "ft-sc-disn-01-gateway",
    },
    "WO-DESIGN-M0-WO-DAG-01": {
        "targetBuild": "V1R100C10B07",
        "deliveryClass": "integration-coupled",
        "deliveryMilestone": "C10",
    },
    "WO-DESIGN-M0-GOV-CONSOLE-01": {
        "targetBuild": "V1R100C10B08",
        "deliveryClass": "standalone",
        "deliveryMilestone": "C10",
    },
    "WO-DESIGN-M0-MEETING-01": {
        "targetBuild": "V1R100C10B09",
        "deliveryClass": "integration-coupled",
        "deliveryMilestone": "C10",
    },
    "WO-DESIGN-M0-DASHBOARD-01": {
        "targetBuild": "V1R100C10B10",
        "deliveryClass": "standalone",
        "deliveryMilestone": "C10",
    },
    "WO-DESIGN-M0-TRIGGER-01": {
        "targetBuild": "V1R100C10B11",
        "deliveryClass": "integration-coupled",
        "deliveryMilestone": "C10",
    },
    "WO-TEST-M0-GOV-CONSOLE-01": {
        "targetBuild": "V1R100C10B08",
        "deliveryClass": "standalone",
        "deliveryMilestone": "C10",
    },
    "WO-TEST-M0-DASHBOARD-01": {
        "targetBuild": "V1R100C10B10",
        "deliveryClass": "standalone",
        "deliveryMilestone": "C10",
    },
    "WO-MGMT-TR1-QUAD-SYNC": {
        "targetBuild": "V1R100C10B09",
        "deliveryClass": "integration-coupled",
        "deliveryMilestone": "C10",
        "sliceId": "sr-meet-gate",
    },
    "WO-MGMT-M0-STACK-01": {
        "targetBuild": "V1R100C10B13",
        "deliveryClass": "milestone-batch",
        "deliveryMilestone": "C10",
        "sliceId": "slice-integration",
    },
    "WO-MGMT-TR1-SUBMIT": {
        "targetBuild": "V1R100C10B09",
        "deliveryClass": "integration-coupled",
        "deliveryMilestone": "C10",
        "note": "TR1 提交收口；与 B09 meeting 链并行",
    },
    "WO-TR1-REVIEW": {
        "targetBuild": "V1R100C10B09",
        "deliveryClass": "integration-coupled",
        "deliveryMilestone": "C10",
    },
    "WO-DESIGN-M0-SCHED-REV-R2": {
        "targetBuild": "V1R100C10B07",
        "deliveryClass": "integration-coupled",
        "deliveryMilestone": "C10",
    },
    "WO-TEST-M0-TRIGGER-01": {
        "targetBuild": "V1R100C10B12",
        "deliveryClass": "integration-coupled",
        "deliveryMilestone": "C10",
        "note": "trigger 全链验收；primary build B12",
    },
    "WO-INFRA-AG-MEMORY-ONBOARD-01": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
    },
    "WO-INFRA-CTX-GUARD-01": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
    },
    "WO-INFRA-BRIDGE-02": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
        "sliceId": "inv-1-dispatcher",
    },
    "WO-GOV-DISCIPLINE-01": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
    },
    "WO-MGMT-BASELINE-GATE-01": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
    },
    "WO-OR-CEREBELLUM-SEC-01": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
    },
    "WO-SIM-ORCH-CHECKER-01": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
    },
    "WO-DESIGN-WO-TEMPLATE-HUMAN-01": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
    },
    "WO-DEV-AGDISPATCH-001": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
        "sliceId": "inv-1-dispatcher",
    },
    "WO-DEV-DATA-COMPAT-01": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
    },
    "WO-DEV-HEARTBEAT-WO-V1": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
    },
    "WO-DESIGN-HEARTBEAT-V1": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
    },
    "WO-OPS-TEAM-HEARTBEAT": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
    },
    "WO-TEST-AGENT-RUNNER-01": {
        "targetBuild": "V1R100C10B06",
        "deliveryClass": "infra-cross-cut",
        "deliveryMilestone": "C10",
    },
    "WO-DESIGN-TR2-SR-FLOWTEST": {
        "targetBuild": "backlog",
        "deliveryClass": "backlog",
        "deliveryMilestone": "C10",
        "note": "TR2 草案；C10 GA 后",
    },
    "WO-DESIGN-TR2-SR-VC": {
        "targetBuild": "backlog",
        "deliveryClass": "backlog",
        "deliveryMilestone": "C10",
        "note": "TR2 草案；C10 GA 后",
    },
    "WO-DESIGN-TR3-AR-VC": {
        "targetBuild": "backlog",
        "deliveryClass": "backlog",
        "deliveryMilestone": "C10",
        "note": "TR3 草案；DEL-01 前",
    },
    "WO-REQ-TR2-DECOMPOSE": {
        "targetBuild": "backlog",
        "deliveryClass": "backlog",
        "deliveryMilestone": "C10",
    },
    "WO-DEV-NEURO-GWT-MVP-01": {
        "targetBuild": "backlog",
        "deliveryClass": "backlog",
        "deliveryMilestone": "C10",
        "note": "类脑 MVP；不阻塞 C10 GA",
    },
    "WO-TEST-NEURO-GWT-MVP-01": {
        "targetBuild": "backlog",
        "deliveryClass": "backlog",
        "deliveryMilestone": "C10",
    },
    "WO-MGMT-NEURO-GWT-01": {
        "targetBuild": "backlog",
        "deliveryClass": "backlog",
        "deliveryMilestone": "C10",
    },
}


def load_release_plan(path: Path | None = None) -> dict:
    global _plan_cache
    if path is not None:
        return json.loads(path.read_text(encoding="utf-8"))
    if _plan_cache is not None:
        return _plan_cache
    ptr = load_active_pointer()
    if ptr is None:
        raise FileNotFoundError("release-plan-active pointer missing")
    fp = resolve_plan_path(ptr)
    if fp is None or not fp.is_file():
        rel = (ptr.get("planPath") or "?").strip()
        raise FileNotFoundError(f"active plan file missing: {rel}")
    _plan_cache = json.loads(fp.read_text(encoding="utf-8"))
    return _plan_cache


def _build_key(b: dict) -> str:
    return str(b.get("versionString") or b.get("id") or "")


def slice_to_build_map(plan: dict | None = None) -> dict[str, str]:
    plan = plan or load_release_plan()
    out: dict[str, str] = {}
    for b in plan.get("builds") or []:
        vs = _build_key(b)
        if not vs:
            continue
        for s in b.get("slices") or []:
            out[str(s)] = vs
    return out


def build_to_meta(plan: dict | None = None) -> dict[str, dict]:
    plan = plan or load_release_plan()
    return {
        _build_key(b): b
        for b in (plan.get("builds") or [])
        if _build_key(b)
    }


def wo_to_slices_from_registry(path: Path | None = None) -> dict[str, list[str]]:
    fp = path or SLICE_REGISTRY
    if not fp.is_file():
        return {}
    reg = json.loads(fp.read_text(encoding="utf-8"))
    out: dict[str, list[str]] = {}
    for sl in reg.get("slices") or []:
        sid = sl.get("id")
        if not sid:
            continue
        for wid in sl.get("woIds") or []:
            out.setdefault(str(wid), []).append(str(sid))
    return out


def _build_rank(version: str) -> int:
    if version == "backlog":
        return 999
    if version == "V1R100C10":
        return 900
    m = re.match(r"^V1R100C10B(\d{2})$", version)
    if m:
        return int(m.group(1))
    if version.startswith("V1R100C10B"):
        return int(version.replace("V1R100C10B", "") or "0")
    return 998


def _extract_slice_from_wo(wo: dict) -> list[str]:
    found: list[str] = []
    gs = wo.get("gitStrategy") or {}
    if gs.get("sliceId"):
        found.append(str(gs["sliceId"]))
    rb = wo.get("runtimeBinding") or {}
    if isinstance(rb, dict) and rb.get("sliceId"):
        found.append(str(rb["sliceId"]))
    links = wo.get("links") or {}
    if isinstance(links, dict):
        sr = links.get("sliceRef") or ""
        if "#" in str(sr):
            found.append(str(sr).split("#", 1)[1])
    reg_map = wo_to_slices_from_registry()
    found.extend(reg_map.get(wo.get("id") or "", []))
    # 去重保序
    seen: set[str] = set()
    uniq: list[str] = []
    for s in found:
        if s and s not in seen:
            seen.add(s)
            uniq.append(s)
    return uniq


def infer_release_plan(wo: dict, plan: dict | None = None) -> dict[str, Any]:
    ptr = load_active_pointer()
    if plan is None:
        try:
            plan = load_release_plan()
        except FileNotFoundError:
            plan = {"builds": []}
    wid = wo.get("id") or "?"
    s2b = slice_to_build_map(plan)
    bmeta = build_to_meta(plan)

    ov = WO_OVERRIDES.get(wid, {})
    slices = _extract_slice_from_wo(wo)
    slice_id = ov.get("sliceId") or (slices[0] if slices else None)

    default_milestone = (ptr.get("activeMilestone") if ptr else None) or "C10"
    target_build = ov.get("targetBuild")
    delivery_class = ov.get("deliveryClass")
    delivery_milestone = ov.get("deliveryMilestone", default_milestone)

    if not target_build and slices:
        builds = [s2b[s] for s in slices if s in s2b]
        if builds:
            target_build = min(builds, key=_build_rank)

    if not delivery_class and target_build and target_build in bmeta:
        delivery_class = bmeta[target_build].get("deliveryClass") or "standalone"
    if not delivery_class:
        delivery_class = "standalone"

    if not target_build:
        target_build = "backlog"
        delivery_class = "backlog"

    plan_ref = (ptr.get("planPath") if ptr else "") or ""
    plan_doc = (ptr.get("planDoc") if ptr else "") or ""
    rp: dict[str, Any] = {
        "schemaVersion": "wo-release-plan-v1",
        "planRef": plan_ref,
        "planDoc": plan_doc,
        "deliveryMilestone": delivery_milestone,
        "targetBuild": target_build,
        "deliveryClass": delivery_class,
        "inferredFrom": ov.get("note") or ("override" if wid in WO_OVERRIDES else "slice-registry"),
    }
    if slice_id:
        rp["sliceId"] = slice_id
    if slices and len(slices) > 1:
        rp["sliceIds"] = slices
    if ov.get("note"):
        rp["note"] = ov["note"]
    return rp


def lint_release_plan(wo: dict, plan: dict | None = None) -> list[str]:
    ptr = load_active_pointer()
    if ptr is None:
        return []

    plan_path = resolve_plan_path(ptr)
    if plan_path is None or not plan_path.is_file():
        rel = (ptr.get("planPath") or "?").strip()
        return [
            f"releasePlan lint unavailable: active plan file missing: {rel}"
            "（见 release-plan-active-v1.json）"
        ]

    if plan is None:
        plan = load_release_plan(plan_path)

    allowed_milestones = _get_allowed_milestones(ptr)
    build_re = _get_build_re(ptr)

    issues: list[str] = []
    wid = wo.get("id") or "?"
    rp = wo.get("releasePlan")
    if not isinstance(rp, dict):
        return [f"{wid}: missing releasePlan object"]

    plan_ref = (rp.get("planRef") or "").strip()
    if not plan_ref:
        issues.append(f"{wid}: releasePlan.planRef required")
    else:
        pref = VC / plan_ref
        if not pref.is_file():
            issues.append(f"{wid}: releasePlan.planRef not found: {plan_ref}")

    dm = (rp.get("deliveryMilestone") or "").strip()
    if allowed_milestones and dm not in allowed_milestones:
        allowed_str = "|".join(sorted(allowed_milestones))
        issues.append(f"{wid}: releasePlan.deliveryMilestone must be {allowed_str}")

    tb = (rp.get("targetBuild") or "").strip()
    if not tb:
        issues.append(f"{wid}: releasePlan.targetBuild required")
    elif build_re and tb not in ("backlog",) and not build_re.match(tb):
        issues.append(f"{wid}: releasePlan.targetBuild invalid: {tb}")

    dc = (rp.get("deliveryClass") or "").strip()
    if dc not in VALID_DELIVERY_CLASS:
        issues.append(f"{wid}: releasePlan.deliveryClass invalid: {dc}")

    known_builds = {_build_key(b) for b in plan.get("builds") or [] if _build_key(b)}
    if tb not in ("backlog",) and tb not in known_builds:
        issues.append(f"{wid}: targetBuild {tb} not in release plan builds[]")

    s2b = slice_to_build_map(plan)
    slice_id = rp.get("sliceId")
    if slice_id and tb not in ("backlog",) and slice_id in s2b:
        expected = s2b[slice_id]
        # 允许 WO 挂里程碑 build（如 STACK→B13）或 note 说明
        if expected != tb and wo.get("id") not in WO_OVERRIDES:
            issues.append(
                f"{wid}: sliceId {slice_id} maps to {expected} but targetBuild={tb}"
            )

    gs_slice = (wo.get("gitStrategy") or {}).get("sliceId")
    if gs_slice and slice_id and gs_slice != slice_id:
        issues.append(
            f"{wid}: releasePlan.sliceId ({slice_id}) != gitStrategy.sliceId ({gs_slice})"
        )

    return issues


def apply_release_plan(wo: dict, plan: dict | None = None, *, force: bool = False) -> dict:
    """返回更新后的 WO 副本。"""
    out = dict(wo)
    if force or "releasePlan" not in out:
        out["releasePlan"] = infer_release_plan(out, plan)
    else:
        # 合并：保留 hand-edited note，刷新 planRef/planDoc
        inferred = infer_release_plan(out, plan)
        merged = dict(inferred)
        existing = out.get("releasePlan") or {}
        if isinstance(existing, dict) and existing.get("note"):
            merged["note"] = existing["note"]
        out["releasePlan"] = merged
    return out


def aggregate_work_orders(plan: dict | None = None) -> dict[str, list[str]]:
    """从全部 WO 聚合 build → woIds[]。"""
    plan = plan or load_release_plan()
    wo_dir = VC / "data/work-orders"
    by_build: dict[str, list[str]] = {}
    for fp in sorted(wo_dir.glob("WO-*.json")):
        wo = json.loads(fp.read_text(encoding="utf-8"))
        rp = wo.get("releasePlan") or {}
        tb = rp.get("targetBuild")
        if not tb or tb == "backlog":
            continue
        by_build.setdefault(str(tb), []).append(wo.get("id") or fp.stem)
    for k in by_build:
        by_build[k] = sorted(set(by_build[k]))
    return by_build
