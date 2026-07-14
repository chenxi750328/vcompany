#!/usr/bin/env python3
"""提出人确认 · attestation 与调用方门禁（M2）。"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from vcompany_paths import VC

EVIDENCE_SCHEMA = "reporter-confirm-evidence-v1"
BLOCKED_CALLERS = frozenset(
    {
        "cursor-agent-session",
        "ag-chenzhenggu",
        "ag-chenxiaoer",
        "issue_flow",
    }
)
PRIVILEGED = frozenset({"human-vp", "human-ceo"})
NON_REPORTER_CLOSERS = frozenset({"ag-chenzhenggu", "issue_flow", "cursor-agent-session"})

_MEMBER_DIR = re.compile(r"^data/([a-z0-9-]+)/outbox/")


def member_data_dir(member_id: str) -> Path:
    slug = member_id.replace("ag-", "") if member_id.startswith("ag-") else member_id
    if member_id.startswith("human-"):
        slug = member_id
    return VC / "data" / slug


def assert_caller_allowed() -> str:
    caller = (os.environ.get("REPORTER_CONFIRM_CALLER") or "unknown").strip()
    if caller in BLOCKED_CALLERS:
        raise SystemExit(
            f"FAIL caller={caller} 禁止调用 reporter-confirm（编排/QA/PO 不得代签；须提出人 AG outbox 证据）"
        )
    return caller


def _evidence_path_ok(member_id: str, evidence_path: Path) -> bool:
    try:
        rel = evidence_path.resolve().relative_to(VC.resolve()).as_posix()
    except ValueError:
        return False
    m = _MEMBER_DIR.match(rel)
    if not m:
        return False
    slug = member_id.replace("ag-", "") if member_id.startswith("ag-") else member_id
    if member_id.startswith("human-"):
        slug = member_id
    return m.group(1) == slug


def load_and_validate_evidence(
    *,
    by: str,
    evidence: str,
    action: str,
    target_id: str,
) -> dict:
    if by in PRIVILEGED and not evidence:
        raise SystemExit("FAIL human-vp/ceo 也须 --evidence（data/human-vp/outbox/ 或 human-ceo/outbox/）")
    if not evidence:
        raise SystemExit(
            "FAIL 缺少 --evidence：须 data/<member>/outbox/reporter-confirm-*.json "
            "（提出人 AG 审阅 assignee 证据后自签）"
        )
    fp = Path(evidence)
    if not fp.is_file():
        fp = VC / evidence
    if not fp.is_file():
        raise SystemExit(f"FAIL evidence 不存在: {evidence}")
    if not _evidence_path_ok(by, fp):
        raise SystemExit(
            f"FAIL evidence 须在提出人 outbox：data/<{by}>/outbox/…，实际 {fp.relative_to(VC)}"
        )
    payload = json.loads(fp.read_text(encoding="utf-8"))
    if payload.get("schemaVersion") != EVIDENCE_SCHEMA:
        raise SystemExit(f"FAIL evidence schemaVersion 须 {EVIDENCE_SCHEMA}")
    if payload.get("memberId") != by:
        raise SystemExit(f"FAIL evidence.memberId={payload.get('memberId')} ≠ --by {by}")
    if payload.get("action") != action:
        raise SystemExit(f"FAIL evidence.action={payload.get('action')} ≠ {action}")
    if payload.get("targetId") and payload.get("targetId") != target_id:
        raise SystemExit(f"FAIL evidence.targetId ≠ {target_id}")
    forbidden = payload.get("callerForbidden") or list(BLOCKED_CALLERS)
    caller = os.environ.get("REPORTER_CONFIRM_CALLER") or "unknown"
    if caller in forbidden:
        raise SystemExit(f"FAIL evidence 禁止 caller={caller}")
    if payload.get("createdBy") in BLOCKED_CALLERS:
        raise SystemExit(f"FAIL evidence.createdBy={payload.get('createdBy')} 为编排代签")
    return payload


def scan_proxy_closures() -> list[dict]:
    """无 confirmEvidence / reporterSignoffEvidence 的 closure 视为代签嫌疑（M4）。"""
    from review_lib import load_review, list_review_files, _issue_reporter_member_id, _load_json

    suspects: list[dict] = []
    issues_dir = VC / "data" / "issues"
    for fp in list_review_files():
        r = load_review(fp.stem if hasattr(fp, "stem") else fp.name.replace(".json", ""))
        if isinstance(fp, Path):
            r = json.loads(fp.read_text(encoding="utf-8"))
        cl = r.get("closure") or {}
        if not cl.get("verdict"):
            continue
        evidence_refs = []
        if cl.get("evidenceRef"):
            evidence_refs.append(cl["evidenceRef"])
        for ref in r.get("reporterSignoffEvidence") or []:
            evidence_refs.append(ref)
        signoffs = r.get("reporterSignoffs") or []
        closed_by = cl.get("closedBy") or ""
        reason = None
        if closed_by in NON_REPORTER_CLOSERS:
            reason = "closedBy_blocked_role"
        elif r.get("targetType") == "document" and signoffs and not evidence_refs:
            reason = "document_closure_without_evidence"
        elif r.get("targetType") == "issue" and not cl.get("evidenceRef"):
            reason = "issue_rev_closure_without_evidence"
        if reason:
            suspects.append(
                {
                    "reviewId": r.get("reviewId"),
                    "reason": reason,
                    "closedBy": closed_by,
                    "signoffs": signoffs,
                    "evidenceRefs": evidence_refs,
                }
            )
    for fp in issues_dir.glob("ISSUE-*.json"):
        issue = _load_json(fp)
        if not issue:
            continue
        rc = issue.get("reporterConfirm") or {}
        if issue.get("status") != "closed" or not rc:
            continue
        if not rc.get("evidence"):
            suspects.append(
                {
                    "issueId": issue.get("id"),
                    "reason": "issue_reporter_confirm_without_evidence",
                    "by": rc.get("by"),
                }
            )
    return suspects
