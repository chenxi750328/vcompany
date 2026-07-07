#!/usr/bin/env python3
"""回退作弊关单：REV closure/signoff + 非提出人 closed 的 comment + 无 evidence 的 issue 关单。

  python3 scripts/review-governance-full-rollback.py --dry-run
  python3 scripts/review-governance-full-rollback.py --apply
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from review_lib import (  # noqa: E402
    _COMMENT_CLOSED,
    _COMMENT_OPEN,
    _issue_reporter_member_id,
    _load_json,
    _maybe_close_review,
    _recompute_summary,
    list_review_files,
    save_review,
    sync_issue_review,
)
from vcompany_paths import VC  # noqa: E402

ISSUES_DIR = VC / "data" / "issues"
NOTIFY_OUT = VC / "data/chenxiaoer/outbox/PO-REPORTER-RECONFIRM-20260707.json"

NON_REPORTER = frozenset({"ag-chenzhenggu", "issue_flow", "cursor-agent-session", "ag-chenxiaoer"})
PRIVILEGED = frozenset({"human-vp", "human-ceo"})


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat()


def _comment_cheated(c: dict) -> bool:
    if c.get("status") not in _COMMENT_CLOSED:
        return False
    author = (c.get("author") or "").strip()
    resolved_by = (c.get("resolvedBy") or "").strip()
    if not resolved_by:
        return True
    if resolved_by in NON_REPORTER:
        return True
    if author and author not in ("ag-unknown", "issue_flow") and resolved_by != author:
        if resolved_by in PRIVILEGED:
            return not (c.get("resolution") or "").strip()
        return True
    return False


def rollback_reviews(*, apply: bool) -> dict:
    stats = {"reviews": 0, "comments_reopened": 0, "closure_cleared": 0}
    reporters: dict[str, list[dict]] = {}
    for fp in list_review_files():
        r = _load_json(fp)
        if not r:
            continue
        rid = r.get("reviewId") or fp.stem
        changed = False
        cl = r.get("closure") or {}
        if cl.get("verdict") or r.get("reporterSignoffs") or r.get("reporterSignoffEvidence"):
            stats["closure_cleared"] += 1
            if apply:
                r["reporterSignoffs"] = []
                r["reporterSignoffEvidence"] = []
                r["closure"] = {
                    "verdict": None,
                    "closedAt": None,
                    "closedBy": None,
                    "note": "回滚：须提出人 outbox 证据后重新确认",
                }
            changed = True
        for c in r.get("comments") or []:
            if not _comment_cheated(c):
                continue
            stats["comments_reopened"] += 1
            author = c.get("author") or "unknown"
            reporters.setdefault(author, []).append(
                {
                    "reviewId": rid,
                    "commentId": c.get("commentId"),
                    "severity": c.get("severity"),
                    "wasResolvedBy": c.get("resolvedBy"),
                }
            )
            if apply:
                c["status"] = "open"
                c["resolvedAt"] = None
                c["resolvedBy"] = None
                c["resolution"] = None
            changed = True
        if changed:
            stats["reviews"] += 1
            if apply:
                _recompute_summary(r)
                _maybe_close_review(r)
                save_review(r)
    return {"stats": stats, "reporters": reporters}


def _issue_status_before_cheat(issue: dict) -> str:
    iid = issue.get("id") or ""
    if iid == "ISSUE-REVIEW-CLOSURE-20260703-001":
        return "fix_done"
    rc = issue.get("reporterConfirm") or {}
    if isinstance(rc, dict) and rc.get("status") == "pending":
        return issue.get("status") or "open"
    for h in reversed(issue.get("history") or []):
        st = h.get("status")
        if st and st not in ("closed",):
            return st
        act = h.get("action") or ""
        if act in ("opened", "fix_done", "fix_in_progress", "open"):
            return h.get("status") or ("fix_done" if act == "fix_done" else "open")
    return "open"


def rollback_issues(*, apply: bool) -> dict:
    stats = {"issues_touched": 0, "reporter_confirm_removed": 0}
    issue_reporters: dict[str, list[dict]] = {}
    for fp in sorted(ISSUES_DIR.glob("ISSUE-*.json")):
        issue = _load_json(fp)
        if not issue:
            continue
        iid = issue.get("id") or fp.stem
        rc = issue.get("reporterConfirm") or {}
        cheat = False
        if issue.get("status") == "closed" and isinstance(rc, dict):
            if rc.get("required") and rc.get("status") == "pending":
                pass
            elif not rc.get("evidence") and rc.get("by"):
                cheat = True
            elif isinstance(rc, dict) and rc.get("at") and not rc.get("evidence"):
                cheat = True
        if iid == "ISSUE-REVIEW-CLOSURE-20260703-001" and issue.get("status") == "closed":
            cheat = True
        if not cheat and issue.get("closePath") == "reporter_confirm" and not rc.get("evidence"):
            if issue.get("status") == "closed":
                cheat = True
        if iid == "ISSUE-20260630-L1-REGISTRY-DRIFT" and issue.get("status") == "open":
            # VP 已 resolved 修复；待提出人确认，非重新 open 修复
            issue["status"] = "fix_done"
            issue["reporterConfirm"] = {
                "required": True,
                "by": _issue_reporter_member_id(issue) or "ag-chenfangzhu",
                "status": "pending",
                "note": "VP resolved 2026-06-30；须提出人 outbox 证据后 reporter-confirm",
            }
            issue.setdefault("history", []).append(
                {
                    "ts": _now(),
                    "action": "status_fix_done_await_reporter",
                    "by": "human-vp",
                    "note": "回滚后：修复已由 VP 完成，仅缺提出人确认",
                }
            )
            fp.write_text(json.dumps(issue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            sync_issue_review(iid)
            continue
        stats["issues_touched"] += 1
        reporter = _issue_reporter_member_id(issue) or issue.get("reporter") or "unknown"
        if isinstance(reporter, dict):
            reporter = reporter.get("memberId") or "unknown"
        issue_reporters.setdefault(str(reporter), []).append({"issueId": iid, "title": issue.get("title")})
        if apply:
            new_status = _issue_status_before_cheat(issue)
            issue["status"] = new_status
            if isinstance(issue.get("reporterConfirm"), dict) and issue["reporterConfirm"].get("evidence"):
                pass
            else:
                if "reporterConfirm" in issue and not issue["reporterConfirm"].get("required"):
                    issue.pop("reporterConfirm", None)
                    stats["reporter_confirm_removed"] += 1
                elif isinstance(issue.get("reporterConfirm"), dict):
                    issue["reporterConfirm"] = {
                        "required": True,
                        "by": reporter,
                        "status": "pending",
                        "note": "回滚后须提出人重新确认",
                    }
            issue.pop("closePath", None)
            issue.setdefault("history", []).append(
                {
                    "ts": _now(),
                    "action": "rollback_proxy_close",
                    "by": "human-vp",
                    "status": new_status,
                    "note": "编排/无 evidence 关单回滚；须提出人 outbox + reporter-confirm",
                }
            )
            fp.write_text(json.dumps(issue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            sync_issue_review(iid)
    return {"stats": stats, "issueReporters": issue_reporters}


def write_po_notify(rev_rep: dict | None = None, iss_rep: dict | None = None) -> str:
    """从当前 open comment + 待确认 issue 生成 PO 派活单。"""
    rev_rep = dict(rev_rep or {})
    iss_rep = dict(iss_rep or {})
    for fp in list_review_files():
        r = _load_json(fp)
        if not r:
            continue
        rid = r.get("reviewId") or fp.stem
        for c in r.get("comments") or []:
            if c.get("status") not in _COMMENT_OPEN:
                continue
            author = (c.get("author") or "").strip()
            if not author or author in ("ag-unknown", "issue_flow"):
                continue
            rev_rep.setdefault(author, []).append(
                {
                    "reviewId": rid,
                    "commentId": c.get("commentId"),
                    "severity": c.get("severity"),
                    "status": c.get("status"),
                }
            )
    for fp in sorted(ISSUES_DIR.glob("ISSUE-*.json")):
        issue = _load_json(fp)
        if not issue:
            continue
        iid = issue.get("id") or fp.stem
        rc = issue.get("reporterConfirm") or {}
        reporter = _issue_reporter_member_id(issue)
        if isinstance(issue.get("reporter"), dict):
            reporter = issue["reporter"].get("memberId") or reporter
        need_issue = (
            iid in ("ISSUE-REVIEW-CLOSURE-20260703-001", "ISSUE-20260621-001")
            and issue.get("status") == "fix_done"
        ) or (
            isinstance(rc, dict) and rc.get("required") and rc.get("status") == "pending"
        )
        if need_issue and reporter:
            iss_rep.setdefault(str(reporter), []).append({"issueId": iid, "title": issue.get("title")})
    members = sorted(set(rev_rep.keys()) | set(iss_rep.keys()))
    tasks = []
    seq = 0
    for mid in members:
        if mid in ("ag-unknown", "issue_flow", ""):
            continue
        comments = rev_rep.get(mid, [])
        issues = iss_rep.get(mid, [])
        if not comments and not issues:
            continue
        seq += 1
        tasks.append(
            {
                "seq": seq,
                "memberId": mid,
                "action": "reporter_reconfirm",
                "reviewComments": comments[:50],
                "reviewCommentCount": len(comments),
                "issues": issues,
                "prompt": (
                    f"提出人重新确认 · {mid}\n"
                    f"评审意见 {len(comments)} 条、问题单 {len(issues)} 条待确认。\n"
                    "步骤：1) 阅读 assignee 证据 2) 写 data/<you>/outbox/reporter-confirm-*.json "
                    "3) 提出人 runtime 执行 reporter-confirm.py --evidence …\n"
                    "禁止：编排 Agent 代签。"
                ),
            }
        )
    payload = {
        "schemaVersion": "po-reporter-reconfirm-v1",
        "ts": _now(),
        "source": "review-governance-full-rollback",
        "issuer": "human-vp",
        "title": "提出人重新确认 · 作弊关单回滚后派活",
        "tasks": tasks,
        "dispatchHint": "python3 scripts/ag_dispatch.py --member <id> --task-id PO-RECONFIRM-<id> --source po --prompt '...'",
    }
    NOTIFY_OUT.parent.mkdir(parents=True, exist_ok=True)
    NOTIFY_OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return str(NOTIFY_OUT.relative_to(VC))


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--notify-only", action="store_true", help="仅刷新 PO 派活单")
    args = p.parse_args()
    rev = {"stats": {}, "reporters": {}}
    iss = {"stats": {}, "issueReporters": {}}
    if args.notify_only:
        notify_path = write_po_notify()
    elif args.apply:
        rev = rollback_reviews(apply=True)
        iss = rollback_issues(apply=True)
        notify_path = write_po_notify()
    else:
        rev = rollback_reviews(apply=False)
        iss = rollback_issues(apply=False)
        notify_path = None
    out = {
        "ok": True,
        "apply": args.apply,
        "reviews": rev,
        "issues": iss,
        "notifyOutbox": notify_path,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
