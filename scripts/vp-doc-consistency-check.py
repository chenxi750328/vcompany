#!/usr/bin/env python3
"""VP 代码-文档一致性检查 — pre-commit 钩子。

对暂存区中每个改动文件，扫描 docs/ 目录下的 .md/.json 文档，
找出引用过该文件名的文档；若文档未同时暂存，则打印 WARNING。

用法：
  python3 scripts/vp-doc-consistency-check.py              # 检查 staged
  python3 scripts/vp-doc-consistency-check.py --files a.py b.json  # 指定文件
  python3 scripts/vp-doc-consistency-check.py --fix           # 仅打印需要更新的文档

退出码：0=全部一致或仅 WARNING；2=硬错误。
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[1]

SKIP_PATTERNS = [
    r"/__pycache__/", r"\.pyc$", r"\.log$", r"/\.git/", r"\.backup",
    r".vp-brain-wake", r".vp-stem-state", r".vp-cerebellum-last",
    r"outbox/", r"done/", r"processing/", r"inbox/",
    r"/\.router", r"\.vp-loop",
    r"deepseek-balance-snapshots", r"lingya-billing-archive",
    r"ag-cost-summary\.json",
    r"/memory/", r"/agent-transcripts/",
    r"\.vp-brain-wake\.done\.jsonl",
]

DOC_ROOTS = [
    VC / "docs",
    VC / "tools" / "chenfangzhu",
    VC / "data" / "agent-runtime-profiles.json",
    VC / "data" / "ag-access-catalog.json",
    VC / "data" / "ag-cost-config.json",
    VC / "data" / "vp-cerebellum-config.json",
    VC / "data" / "tr1-or-list.json",
    VC / "data" / "vp-bridge-config.json",
    VC / "DAILY-PLAN-TODAY.md",
    VC / "CONTRIBUTING.md",
    Path.home() / "agentfuture" / "shared_rag" / "private",
]


def should_skip(path: str) -> bool:
    for p in SKIP_PATTERNS:
        if re.search(p, path):
            return True
    return False


def staged_files() -> list[str]:
    raw = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
        capture_output=True, text=True, cwd=str(VC),
    )
    return [l for l in raw.stdout.strip().splitlines() if l and not should_skip(l)]


def short_name(filepath: str) -> str:
    return Path(filepath).name


def scan_doc_for_refs(doc_path: Path, file_names: set[str]) -> dict[str, list[str]]:
    if not doc_path.is_file():
        return {}
    try:
        content = doc_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return {}
    hits: dict[str, list[str]] = {}
    for fn in file_names:
        if fn not in content:
            continue
        for i, line in enumerate(content.splitlines()):
            if fn in line and len(line.strip()) > 3:
                hits.setdefault(fn, []).append(f"L{i+1}: {line.strip()[:120]}")
                if len(hits.get(fn, [])) >= 5:
                    break
    return hits


def collect_doc_paths() -> list[Path]:
    docs: list[Path] = []
    for root in DOC_ROOTS:
        rp = Path(root)
        if rp.is_file():
            docs.append(rp)
        elif rp.is_dir():
            for f in rp.rglob("*"):
                if f.is_file() and f.suffix in (".md", ".json", ".mdc"):
                    docs.append(f)
    return docs


def is_in_staged(staged: list[str], doc_path: Path) -> bool:
    try:
        rel = str(doc_path.relative_to(VC))
    except ValueError:
        return any(str(doc_path) == str((VC / s).resolve()) for s in staged)
    return rel in staged


def main() -> int:
    fix_mode = "--fix" in sys.argv
    files_arg = None
    for i, a in enumerate(sys.argv[1:], 1):
        if a == "--files" and i < len(sys.argv):
            files_arg = sys.argv[i + 1]
            break

    changed_files = files_arg.split() if files_arg else staged_files()
    if not changed_files:
        return 0

    file_names = {short_name(f) for f in changed_files}
    doc_paths = collect_doc_paths()

    warnings: dict[str, list[str]] = {}
    ok_hits: dict[str, list[str]] = {}

    for fpath in changed_files:
        fn = short_name(fpath)
        for doc in doc_paths:
            hits = scan_doc_for_refs(doc, {fn})
            if not hits:
                continue
            try:
                doc_rel = str(doc.relative_to(VC))
            except ValueError:
                doc_rel = str(doc)
            if is_in_staged(changed_files, doc):
                ok_hits.setdefault(fn, []).append(doc_rel)
            else:
                warnings.setdefault(fn, []).append(doc_rel)

    if ok_hits:
        print("OK: Code-doc consistent (docs staged):")
        for fn, docs in sorted(ok_hits.items()):
            print(f"   {fn} -> {', '.join(docs[:3])}")
        print()

    if warnings:
        if fix_mode:
            print("Docs needing update:")
            for fn, docs in sorted(warnings.items()):
                print(f"   {fn}:")
                for d in docs:
                    print(f"     - {d}")
            return 0

        print("WARNING: These docs reference changed files but are NOT staged:")
        for fn, docs in sorted(warnings.items()):
            print(f"   {fn}:")
            for d in sorted(docs)[:5]:
                print(f"     - {d}")
            if len(docs) > 5:
                print(f"     ... and {len(docs)-5} more")
        print()
        print("   -> If docs are fine as-is, proceed (no block)")
        print("   -> Run with --fix to see full list to update")
        return 0

    print("PASS: Code-doc consistency check OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
