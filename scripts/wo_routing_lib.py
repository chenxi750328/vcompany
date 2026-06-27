#!/usr/bin/env python3
"""工单/问题单任务类别路由 — 查 wo-task-routing-v1.json，禁止 VP 口头错派。"""
from __future__ import annotations

import json
import re
from pathlib import Path

VC = Path("/home/cx/vcompany")
ROUTING = VC / "data" / "wo-task-routing-v1.json"
EXCEPTIONS = VC / "data" / "exception-registry.jsonl"


def _load() -> dict:
    if not ROUTING.is_file():
        return {}
    try:
        return json.loads(ROUTING.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def category_row(task_category: str) -> dict | None:
    return (_load().get("categories") or {}).get((task_category or "").strip())


def resolve_task_category(text: str) -> str | None:
    """从 component/title 文本推断 taskCategory。"""
    t = (text or "").lower()
    for row in _load().get("issueComponentMap") or []:
        pat = row.get("pattern") or ""
        if pat and re.search(pat, t, re.IGNORECASE):
            return str(row.get("taskCategory") or "")
    return None


def resolve_owner(task_category: str) -> dict | None:
    row = category_row(task_category)
    if not row:
        return None
    return row.get("owner")


def validate_wo_owner(wo: dict) -> tuple[bool, str]:
    """机读：WO owner 是否与 taskCategory 路由一致。"""
    cat = wo.get("taskCategory") or ""
    row = category_row(cat)
    if not row:
        return True, "no_task_category"
    expected = (row.get("owner") or {}).get("memberId")
    actual = (wo.get("owner") or {}).get("memberId")
    if not expected:
        return True, "no_expected_owner"
    if actual != expected:
        not_allowed = row.get("notOwner") or []
        if actual in not_allowed:
            return False, f"owner_forbidden:{actual} for {cat} ({row.get('notOwnerReason', '')})"
        return False, f"owner_mismatch:expected={expected},actual={actual},category={cat}"
    return True, "ok"


def enrich_wo_from_category(wo: dict, task_category: str) -> dict:
    """按类别补全 plan/skillRef/accountable（不覆盖已有非空字段）。"""
    row = category_row(task_category)
    if not row:
        return wo
    out = dict(wo)
    out["taskCategory"] = task_category
    out["routingRef"] = "data/wo-task-routing-v1.json"
    if row.get("owner") and not out.get("owner"):
        out["owner"] = row["owner"]
    if row.get("accountable") and not out.get("accountable"):
        out["accountable"] = row["accountable"]
    plan = dict(out.get("plan") or {})
    src = row.get("plan") or {}
    for k, v in src.items():
        plan.setdefault(k, v)
    out["plan"] = plan
    if row.get("skillRef") and not out.get("skillRef"):
        out["skillRef"] = row["skillRef"]
    if row.get("kindHint") and out.get("kind") == "dev" and row["kindHint"] != "dev":
        out.setdefault("kindNote", f"kind={out.get('kind')} 建议 {row['kindHint']}（见 taskCategory）")
    return out


def governance_ref() -> str:
    row = _load()
    return str(row.get("governanceRef") or "docs/05-arch/调度策略与分派治理_V1.md")


def vp_optimization_policy() -> dict:
    return _load().get("vpOptimization") or {}


def is_vp_optimization_allowed(action: str) -> bool:
    return action in (vp_optimization_policy().get("allowed") or [])


def requires_dual_approval(trigger: str) -> bool:
    """超约束变更须 VP+总裁双批（见 work-order-approval-policy.json）。"""
    policy_path = VC / "data" / "work-order-approval-policy.json"
    if not policy_path.is_file():
        return False
    try:
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    for cat in (policy.get("dualApprovalRequired") or {}).get("categories") or []:
        if trigger in (cat.get("triggers") or []):
            return True
    return False


def _exception_open(exc_id: str) -> bool:
    if not exc_id or not EXCEPTIONS.is_file():
        return False
    for line in EXCEPTIONS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("id") == exc_id and not row.get("resolved", False):
            return True
    return False


def validate_issue_assignee(issue: dict, assignee: str) -> tuple[bool, str]:
    """issue component → taskCategory → 期望 owner。"""
    comp = issue.get("component") or issue.get("title") or ""
    cat = resolve_task_category(str(comp))
    if not cat:
        return True, "no_category_inference"
    owner = resolve_owner(cat)
    if not owner:
        return True, "no_owner_rule"
    expected = owner.get("memberId")
    if assignee == expected or (assignee.startswith("@") and expected == "ag-main"):
        return True, "ok"
    row = category_row(cat)
    if row and assignee in (row.get("notOwner") or []):
        return False, f"assignee_forbidden:{assignee} for {cat}"
    return False, f"issue_owner_mismatch:expected={expected},actual={assignee},category={cat}"


def check_dispatch_gate(
    *,
    member_id: str,
    source: str,
    extra: dict | None = None,
) -> tuple[bool, str, dict]:
    """ag_dispatch 前置：WO/issue 路由与 VP 超约束 exception。"""
    extra = extra or {}
    meta: dict = {"governanceRef": governance_ref()}

    wo = extra.get("wo")
    if isinstance(wo, dict):
        ok, reason = validate_wo_owner(wo)
        meta["taskCategory"] = wo.get("taskCategory")
        if not ok:
            exc = extra.get("exceptionId") or extra.get("exception_id")
            if source.startswith("human-vp") or "vp" in source:
                if exc and _exception_open(str(exc)):
                    meta["exceptionId"] = exc
                    return True, f"exception_override:{reason}", meta
            return False, reason, meta
        actual = (wo.get("owner") or {}).get("memberId")
        if actual and member_id != actual:
            return False, f"dispatch_member_mismatch:wo_owner={actual},member_id={member_id}", meta
        return True, "ok", meta

    issue_id = extra.get("issueId")
    if issue_id:
        issue_path = VC / "data" / "issues" / f"{issue_id}.json"
        if issue_path.is_file():
            try:
                issue = json.loads(issue_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                issue = None
            if issue:
                ok, reason = validate_issue_assignee(issue, member_id)
                if not ok:
                    exc = extra.get("exceptionId") or extra.get("exception_id")
                    if exc and _exception_open(str(exc)):
                        meta["exceptionId"] = exc
                        return True, f"exception_override:{reason}", meta
                    return False, reason, meta

    return True, "no_routing_context", meta
