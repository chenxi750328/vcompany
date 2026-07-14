#!/usr/bin/env python3
"""回滚编排代签的 reporterConfirm / closure / signoff（R1–R3 · M5）。

  python3 scripts/reporter-confirm-rollback.py --dry-run
  python3 scripts/reporter-confirm-rollback.py --apply
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from review_lib import (  # noqa: E402
    _load_json,
    _maybe_close_review,
    _recompute_summary,
    list_review_files,
    save_review,
)
from vcompany_paths import VC  # noqa: E402

ISSUES_DIR = VC / "data" / "issues"
PROXY_WINDOW_PREFIX = "2026-07-07T08:0"
ARCH_COMMENT = "C-20260703161240757"
ARCH_REVIEW = "REV-document-VC-V1-架构设计"
ISSUES_TO_REOPEN = frozenset(
    {
        "ISSUE-REVIEW-CLOSURE-20260703-001",
        "ISSUE-20260630-L1-REGISTRY-DRIFT",
    }
)


def _in_proxy_window(ts: str | None) -> bool:
    return bool(ts and ts.startswith(PROXY_WINDOW_PREFIX))


def rollback_reviews(*, apply: bool) -> list[dict]:
    actions: list[dict] = []
    for fp in list_review_files():
        r = _load_json(fp)
        if not r:
            continue
        cl = r.get("closure") or {}
        closed_at = cl.get("closedAt") or ""
        signoffs = r.get("reporterSignoffs") or []
        has_proxy = (
            _in_proxy_window(closed_at)
            or (signoffs and not (r.get("reporterSignoffEvidence") or cl.get("evidenceRef")))
        )
        if not has_proxy and not signoffs:
            continue
        if not signoffs and not cl.get("verdict"):
            continue
        action = {
            "reviewId": r.get("reviewId"),
            "wasClosure": cl.get("verdict"),
            "wasSignoffs": signoffs,
        }
        actions.append(action)
        if not apply:
            continue
        r["reporterSignoffs"] = []
        r["reporterSignoffEvidence"] = []
        r["closure"] = {
            "verdict": None,
            "closedAt": None,
            "closedBy": None,
            "note": "回滚：编排代签无效 · reporter-confirm-rollback",
        }
        open_n = sum(
            1 for c in r.get("comments") or [] if c.get("status") in ("open", "reopened")
        )
        r["status"] = "ready_to_close" if open_n == 0 else "in_progress"
        if r.get("reviewId") == ARCH_REVIEW:
            for c in r.get("comments") or []:
                if c.get("commentId") != ARCH_COMMENT:
                    continue
                c["status"] = "reopened"
                c["resolvedAt"] = None
                c["resolvedBy"] = None
                c["resolution"] = (
                    "回滚编排代签；待陈克劳审 V1.6 §10 TR1 defer 后真·reporter-confirm"
                )
        _recompute_summary(r)
        _maybe_close_review(r)
        save_review(r)
    return actions


def rollback_issues(*, apply: bool) -> list[dict]:
    actions: list[dict] = []
    for fp in ISSUES_DIR.glob("ISSUE-*.json"):
        issue = _load_json(fp)
        if not issue:
            continue
        rc = issue.get("reporterConfirm") or {}
        iid = issue.get("id") or ""
        if iid not in ISSUES_TO_REOPEN and not _in_proxy_window(rc.get("at")):
            continue
        if issue.get("status") != "closed" or not rc.get("by"):
            continue
        if rc.get("evidence"):
            continue
        action = {"issueId": iid, "wasBy": rc.get("by"), "wasAt": rc.get("at")}
        actions.append(action)
        if not apply:
            continue
        issue["status"] = "fix_done" if iid == "ISSUE-REVIEW-CLOSURE-20260703-001" else "closed"
        if iid == "ISSUE-REVIEW-CLOSURE-20260703-001":
            issue.pop("reporterConfirm", None)
            issue.pop("closePath", None)
            issue.setdefault("history", []).append(
                {
                    "ts": __import__("datetime").datetime.now().astimezone().isoformat(),
                    "action": "rollback_orchestrator_proxy",
                    "by": "human-vp",
                    "note": "撤回编排代签 reporterConfirm；待陈克劳 outbox evidence 后重关",
                }
            )
        elif iid == "ISSUE-20260630-L1-REGISTRY-DRIFT":
            issue.pop("reporterConfirm", None)
            issue["status"] = "closed"
            issue.setdefault("history", []).append(
                {
                    "ts": __import__("datetime").datetime.now().astimezone().isoformat(),
                    "action": "rollback_proxy_reporter_confirm",
                    "by": "human-vp",
                    "note": "移除无 evidence 的 reporterConfirm 字段；VP 历史 resolved 仍有效",
                }
            )
        fp.write_text(json.dumps(issue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return actions


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--dry-run", action="store_true", default=True)
    args = p.parse_args()
    apply = args.apply and not (args.dry_run and not args.apply)
    if args.apply:
        apply = True
    rev = rollback_reviews(apply=apply)
    iss = rollback_issues(apply=apply)
    out = {"ok": True, "apply": apply, "reviews": rev, "issues": iss}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
