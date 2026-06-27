#!/usr/bin/env python3
"""文档内评审批注 — Markdown 块 ↔ review_lib 双向约定。

人写（IDE / 浏览器复制粘贴）：
  > **【评审·BLOCK·陈小五-VP】** §2.1 调度器边界未写清 …

机读同步进 data/reviews/REV-*.json；集成评审看板仅汇总，不要求人在看板里填表。
"""
from __future__ import annotations

import re
from pathlib import Path

VC = Path("/home/cx/vcompany")

# > **【评审·WARN·陈菩提】** 正文…
_MARKER_RE = re.compile(
    r"^>\s*\*\*【评审·(?P<sev>BLOCK|WARN|NOTE|INFO)·(?P<author>[^】]+)】\*\*\s*(?P<body>.*)$",
    re.MULTILINE,
)

_AUTHOR_TO_MEMBER = {
    "陈小五": "human-vp",
    "陈小五-VP": "human-vp",
    "VP": "human-vp",
    "陈菩提": "human-ceo",
    "总裁": "human-ceo",
    "陈方柱": "ag-chenfangzhu",
    "陈方思": "ag-chenfangsi",
    "陈方弦": "ag-chenfangxian",
    "陈小二": "ag-main",
}


def parse_markers(text: str, *, source_ref: str = "") -> list[dict]:
    out: list[dict] = []
    for m in _MARKER_RE.finditer(text):
        author_label = m.group("author").strip()
        body = (m.group("body") or "").strip()
        if not body:
            continue
        member = _AUTHOR_TO_MEMBER.get(author_label, author_label)
        out.append(
            {
                "author": member,
                "authorLabel": author_label,
                "severity": m.group("sev"),
                "body": body,
                "category": "defect" if m.group("sev") in ("BLOCK", "WARN") else "general",
                "location": {"file": source_ref, "line": text[: m.start()].count("\n") + 1},
                "source": "document_marker",
                "sourceRef": f"{source_ref}:{m.start()}",
                "status": "open",
            }
        )
    return out


def format_marker(
    *,
    severity: str = "NOTE",
    author_label: str = "陈小五-VP",
    body: str,
    section: str = "",
) -> str:
    """生成可粘贴进 Markdown 的批注行。"""
    sev = severity.upper() if severity else "NOTE"
    text = body.strip()
    if section and not text.startswith("§"):
        text = f"{section} {text}".strip()
    return f"> **【评审·{sev}·{author_label}】** {text}\n"


def _live_marker_bodies(text: str, source_ref: str) -> set[str]:
    return {(row["authorLabel"], row["body"].strip()) for row in parse_markers(text, source_ref=source_ref)}


def reconcile_markers(review: dict, text: str, rel: str) -> int:
    """文档里已删的批注块，从评审 JSON 移除（仅 document_marker）。"""
    live = _live_marker_bodies(text, rel)
    removed = 0
    kept: list[dict] = []
    for c in review.get("comments") or []:
        if c.get("source") != "document_marker":
            kept.append(c)
            continue
        key = (c.get("authorLabel") or c.get("author"), (c.get("body") or "").strip())
        if key in live:
            kept.append(c)
        else:
            removed += 1
    review["comments"] = kept
    return removed


def import_markers_into_review(review_id: str, doc_path: str) -> dict:
    if str(VC / "scripts") not in __import__("sys").path:
        __import__("sys").path.insert(0, str(VC / "scripts"))
    from review_lib import _append_if_new, load_review, save_review  # noqa: E402

    rel = doc_path.lstrip("/")
    full = VC / rel
    if not full.is_file():
        raise ValueError(f"document not found: {doc_path}")
    text = full.read_text(encoding="utf-8")
    review = load_review(review_id)
    removed = reconcile_markers(review, text, rel)
    added = 0
    for row in parse_markers(text, source_ref=rel):
        if _append_if_new(
            review,
            author=row["author"],
            author_kind="human" if row["author"].startswith("human-") else "ag",
            body=row["body"],
            severity=row["severity"],
            category=row["category"],
            source="document_marker",
            source_ref=row["sourceRef"],
            location=row["location"],
            status=row["status"],
        ):
            added += 1
    if added or removed:
        review["status"] = "in_progress"
    save_review(review)
    markers = parse_markers(text, source_ref=rel)
    return {
        "reviewId": review_id,
        "path": rel,
        "imported": added,
        "removed": removed,
        "markersInFile": len(markers),
    }
