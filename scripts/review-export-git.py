#!/usr/bin/env python3
"""评审意见 Git 可读导出 — JSON 真源 + Markdown 镜像（便于 diff / blame）。

  python3 scripts/review-export-git.py
  python3 scripts/review-export-git.py --check   # CI：镜像与 JSON 不一致则 exit 1
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
VC = _SCRIPTS.parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from review_lib import list_review_files, _load_json  # noqa: E402

EXPORT_DIR = VC / "docs/03-ipd/review-exports"
INDEX = EXPORT_DIR / "INDEX.md"


def _slug(review_id: str) -> str:
    return review_id.replace("/", "_")


def _comment_block(c: dict) -> str:
    loc = c.get("location") or {}
    if isinstance(loc, str):
        file_ref = loc
    else:
        file_ref = loc.get("file") or loc.get("path") or ""
    lines = [
        f"### {c.get('commentId')} · {c.get('severity')} · {c.get('status')}",
        "",
        f"- **author**: {c.get('author')} ({c.get('authorLabel') or ''})",
        f"- **category**: {c.get('category')}",
        f"- **location**: {file_ref}",
        f"- **resolvedBy**: {c.get('resolvedBy') or '—'}",
        "",
        (c.get("body") or "").strip(),
        "",
    ]
    if c.get("resolution"):
        lines.extend(["**resolution**:", "", (c.get("resolution") or "").strip(), ""])
    return "\n".join(lines)


def export_review(r: dict) -> str:
    rid = r.get("reviewId") or "UNKNOWN"
    cl = r.get("closure") or {}
    header = [
        f"# {rid}",
        "",
        f"- target: {r.get('targetRef')}",
        f"- status: {r.get('status')}",
        f"- closure: {cl.get('verdict') or 'null'}",
        f"- updatedAt: {r.get('updatedAt') or '—'}",
        "",
        "## Comments",
        "",
    ]
    comments = sorted(r.get("comments") or [], key=lambda x: x.get("ts") or "")
    body = "\n".join(header) + "\n".join(_comment_block(c) for c in comments)
    return body + "\n"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true", help="仅校验镜像是否过期")
    args = p.parse_args()
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    stale: list[str] = []
    index_lines = [
        "# 评审意见 Git 镜像",
        "",
        "> 真源：`data/reviews/REV-*.json` · 本目录由 `review-export-git.py` 生成，供 git diff/blame。",
        "",
        "| reviewId | 文件 | comments |",
        "|----------|------|----------|",
    ]
    for fp in list_review_files():
        r = _load_json(fp)
        if not r:
            continue
        rid = r.get("reviewId") or fp.stem
        md = export_review(r)
        out = EXPORT_DIR / f"{_slug(rid)}.md"
        digest = hashlib.sha256(md.encode()).hexdigest()[:16]
        if out.is_file():
            old = out.read_text(encoding="utf-8")
            if hashlib.sha256(old.encode()).hexdigest()[:16] != digest and args.check:
                stale.append(rid)
        if not args.check:
            out.write_text(md, encoding="utf-8")
        n = len(r.get("comments") or [])
        index_lines.append(f"| `{rid}` | [{_slug(rid)}.md]({_slug(rid)}.md) | {n} |")
    index_lines.append("")
    if not args.check:
        INDEX.write_text("\n".join(index_lines), encoding="utf-8")
    if args.check and stale:
        print("STALE exports:", ", ".join(stale), file=sys.stderr)
        return 1
    if not args.check:
        print(f"OK exported {len(list_review_files())} reviews → {EXPORT_DIR.relative_to(VC)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
