#!/usr/bin/env python3
"""提出人确认关闭 — 检视意见 / 问题单（须 outbox evidence · M2）。

正常关单：
  # 1. 提出人 AG 先写 evidence（Subagent / inbox 消费后落盘）
  # 2. 提出人侧执行（REPORTER_CONFIRM_CALLER 非编排）

  python3 scripts/reporter-confirm.py issue \\
    --issue ISSUE-REVIEW-CLOSURE-20260703-001 \\
    --by ag-chenkelao \\
    --evidence data/chenkelao/outbox/reporter-confirm-issue-REVIEW-CLOSURE.json \\
    --note "已审 assignee 证据"

  python3 scripts/reporter-confirm.py signoff \\
    --review REV-document-M0-dashboard-design \\
    --by ag-chenkelao \\
    --evidence data/chenkelao/outbox/reporter-confirm-signoff-dashboard-design.json

验收落地：python3 scripts/reporter-confirm-governance-gate.py --gate
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from reporter_confirm_lib import (  # noqa: E402
    PRIVILEGED,
    assert_caller_allowed,
    load_and_validate_evidence,
)
from review_lib import (  # noqa: E402
    _issue_reporter_member_id,
    _recompute_summary,
    close_review,
    load_review,
    resolve_comment,
    save_review,
    sync_issue_review,
)
from vcompany_paths import VC  # noqa: E402

ISSUES_DIR = VC / "data" / "issues"


def _comment_authors(review: dict) -> set[str]:
    authors: set[str] = set()
    for c in review.get("comments") or []:
        author = (c.get("author") or "").strip()
        if author and author not in ("ag-unknown", "issue_flow"):
            authors.add(author)
    return authors


def _apply_author_signoff(review: dict, by: str, note: str, *, force: bool) -> int:
    updated = 0
    stamp = note or f"提出人确认 · {by}"
    for c in review.get("comments") or []:
        if (c.get("author") or "") != by:
            continue
        if c.get("resolution") and not force:
            continue
        if c.get("status") in ("open", "reopened"):
            c["status"] = "fixed"
        c["resolvedBy"] = by
        c["resolvedAt"] = __import__("datetime").datetime.now().astimezone().isoformat()
        c["resolution"] = stamp
        updated += 1
    return updated


def _attach_evidence(review: dict, by: str, evidence_path: str) -> None:
    rel = evidence_path
    if Path(evidence_path).is_absolute():
        try:
            rel = Path(evidence_path).resolve().relative_to(VC.resolve()).as_posix()
        except ValueError:
            rel = evidence_path
    refs = list(dict.fromkeys((review.get("reporterSignoffEvidence") or []) + [rel]))
    review["reporterSignoffEvidence"] = refs
    signoffs = list(dict.fromkeys((review.get("reporterSignoffs") or []) + [by]))
    review["reporterSignoffs"] = signoffs


def _load_issue(issue_id: str) -> dict:
    fp = ISSUES_DIR / f"{issue_id}.json"
    if not fp.is_file():
        raise SystemExit(f"FAIL unknown issue: {issue_id}")
    return json.loads(fp.read_text(encoding="utf-8"))


def _save_issue(issue: dict) -> None:
    fp = ISSUES_DIR / f"{issue['id']}.json"
    fp.write_text(json.dumps(issue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _assert_author(review: dict, comment_id: str, by: str) -> dict:
    review = load_review(review["reviewId"] if "reviewId" in review else review)
    rid = review["reviewId"]
    c = next((x for x in review.get("comments") or [] if x.get("commentId") == comment_id), None)
    if not c:
        raise SystemExit(f"FAIL unknown comment {comment_id} in {rid}")
    author = c.get("author") or ""
    if by != author and by not in PRIVILEGED:
        raise SystemExit(
            f"FAIL comment 提出人={author}，{by} 无权确认（争议请走 CCB + --ccb-topic）"
        )
    return c


def _add_evidence_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument("--evidence", required=True, help="data/<member>/outbox/reporter-confirm-*.json")
    p.add_argument("--force", action="store_true", help="human-vp 覆盖已有 resolution（须 --by human-vp）")


def cmd_comment(args: argparse.Namespace) -> int:
    assert_caller_allowed()
    load_and_validate_evidence(by=args.by, evidence=args.evidence, action="comment", target_id=args.comment)
    _assert_author({"reviewId": args.review}, args.comment, args.by)
    resolve_comment(
        args.review,
        args.comment,
        status=args.status,
        resolved_by=args.by,
        resolution=args.resolution or f"提出人确认 · {args.by}",
    )
    review = load_review(args.review)
    cl = review.get("closure") or {}
    cl["evidenceRef"] = args.evidence
    review["closure"] = cl
    save_review(review)
    print(f"OK comment {args.comment} → {args.status} by {args.by}")
    return 0


def cmd_withdraw(args: argparse.Namespace) -> int:
    assert_caller_allowed()
    review = load_review(args.review)
    c = _assert_author(review, args.comment, args.by)
    resolve_comment(
        args.review,
        args.comment,
        status="wontfix",
        resolved_by=args.by,
        resolution=args.reason or "误贴撤回",
    )
    print(f"OK withdraw {args.comment} ({c.get('author')})")
    return 0


def cmd_signoff(args: argparse.Namespace) -> int:
    assert_caller_allowed()
    if args.force and args.by not in PRIVILEGED:
        raise SystemExit("FAIL --force 仅 human-vp/human-ceo")
    load_and_validate_evidence(by=args.by, evidence=args.evidence, action="signoff", target_id=args.review)
    review = load_review(args.review)
    if review.get("targetType") != "document":
        raise SystemExit("FAIL signoff 仅用于 document REV")
    authors = _comment_authors(review)
    if args.by not in authors and args.by not in PRIVILEGED:
        raise SystemExit(f"FAIL {args.by} 非本 REV 提出人（authors={sorted(authors)}）")
    n = _apply_author_signoff(
        review, args.by, args.note or f"提出人确认 · {args.by}", force=args.force
    )
    _attach_evidence(review, args.by, args.evidence)
    _recompute_summary(review)
    open_n = int((review.get("defectSummary") or {}).get("open") or 0)
    signoffs = set(review.get("reporterSignoffs") or [])
    if open_n == 0 and (authors <= signoffs or args.by in PRIVILEGED):
        save_review(review)
        verdict = args.verdict or "PASS"
        closed = close_review(
            args.review,
            verdict=verdict,
            by=args.by,
            note=args.note or f"全部提出人 signoff · {args.review}",
        )
        closed["closure"]["evidenceRef"] = args.evidence
        save_review(closed)
        print(f"OK signoff {args.by} ({n} comments) → REV closed {verdict}")
        return 0
    save_review(review)
    pending = sorted(authors - signoffs)
    print(f"OK signoff {args.by} ({n} comments); pending authors: {pending or 'none'}")
    return 0


def cmd_issue(args: argparse.Namespace) -> int:
    assert_caller_allowed()
    load_and_validate_evidence(by=args.by, evidence=args.evidence, action="issue", target_id=args.issue)
    issue = _load_issue(args.issue)
    reporter = _issue_reporter_member_id(issue)
    if args.by != reporter and args.by not in PRIVILEGED:
        raise SystemExit(
            f"FAIL issue 提出人={reporter}，{args.by} 无权关单（争议请 CCB --ccb-topic）"
        )
    if args.ccb_topic:
        issue["ccbTopicId"] = args.ccb_topic
        issue["closePath"] = "ccb_ruling"
    else:
        issue["closePath"] = "reporter_confirm"
    issue["reporterConfirm"] = {
        "by": args.by,
        "at": args.at or __import__("datetime").datetime.now().astimezone().isoformat(),
        "note": args.note or "提出人确认关闭",
        "evidence": args.evidence,
    }
    issue["status"] = "closed"
    issue.setdefault("history", []).append(
        {
            "ts": issue["reporterConfirm"]["at"],
            "action": "reporter_confirmed",
            "by": args.by,
            "note": args.note or "提出人确认关闭",
            "evidence": args.evidence,
        }
    )
    _save_issue(issue)
    sync_issue_review(args.issue)
    print(f"OK issue {args.issue} closed by reporter {args.by}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    pc = sub.add_parser("comment", help="检视意见 · 提出人确认")
    pc.add_argument("--review", required=True)
    pc.add_argument("--comment", required=True)
    pc.add_argument("--by", required=True, help="须为 comment.author")
    pc.add_argument("--status", default="fixed", choices=["fixed", "wontfix", "deferred", "accepted"])
    pc.add_argument("--resolution", default="")
    _add_evidence_arg(pc)
    pc.set_defaults(func=cmd_comment)

    pw = sub.add_parser("withdraw", help="误贴撤回 · 谁贴谁删")
    pw.add_argument("--review", required=True)
    pw.add_argument("--comment", required=True)
    pw.add_argument("--by", required=True, help="须为 comment.author")
    pw.add_argument("--reason", default="")
    pw.set_defaults(func=cmd_withdraw)

    pi = sub.add_parser("issue", help="问题单 · 提出人确认关单")
    pi.add_argument("--issue", required=True)
    pi.add_argument("--by", required=True, help="须为 issue.reporter")
    pi.add_argument("--note", default="")
    pi.add_argument("--at", default="")
    pi.add_argument("--ccb-topic", default="", help="争议关单须 CCB 议题 id")
    _add_evidence_arg(pi)
    pi.set_defaults(func=cmd_issue)

    ps = sub.add_parser("signoff", help="文档 REV · 提出人批量签收")
    ps.add_argument("--review", required=True)
    ps.add_argument("--by", required=True, help="须为 comment.author 之一")
    ps.add_argument("--note", default="")
    ps.add_argument("--verdict", default="PASS", choices=["PASS", "CONDITIONAL", "FAIL"])
    _add_evidence_arg(ps)
    ps.set_defaults(func=cmd_signoff)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
