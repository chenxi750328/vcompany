#!/usr/bin/env python3
"""生成 Git salvage 入库清单（剔除 vcloop/rename）。"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
ARCHIVE_TAG = "archive/pre-salvage-rename-loop-20260627"
SOURCE_BRANCH = "fix/rename-loop-to-vcloop"  # tagged as ARCHIVE_TAG; never merge whole branch

# TR1 deliverables must be cherry-picked explicitly (not only git diff working tree)
MANDATORY_PATHS = frozenset({
    "docs/03-ipd/VC-V1-需求分析和系统设计.md",
    "docs/03-ipd/VC-V1-架构设计.md",
    "data/tr1-or-list.json",
})

EXCLUDE_RE = re.compile(
    r"(^data/ag-ide-loop-registry\.json$|"
    r"^scripts/ag-ide-loop-|"
    r"^scripts/ag_loop_health_lib\.py$|"
    r"^scripts/ag-ide-loop-sentinel-filter\.py$|"
    r"^scripts/bridge-vcloop|"
    r"^scripts/bridge-loop-bridge\.py$|"
    r"^scripts/bridge_loop_lib\.py$|"
    r"^scripts/pm-loop-bridge\.py$|"
    r"^scripts/vp-loop-bridge\.py$|"
    r"^scripts/vp_loop_health_lib\.py$|"
    r"^scripts/chendong-loop-emit\.py$|"
    r"^docs/04-ops/vcloop|"
    r"^\.cursor/commands/vcloop\.md$|"
    r"^data/\.vcloop|^data/\.vp-loop|"
    r"^data/.+/\.vcloop-loop-state\.json$)",
    re.I,
)


def _run(*args: str) -> str:
    return subprocess.check_output(args, cwd=VC, text=True, stderr=subprocess.DEVNULL)


def _paths_from_status() -> set[str]:
    out: set[str] = set()
    raw = _run("git", "status", "--porcelain")
    for line in raw.splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip()
        if path.startswith('"') and path.endswith('"'):
            path = path[1:-1]
        if " -> " in path:
            path = path.split(" -> ", 1)[1].strip().strip('"')
        out.add(path)
    return out


def _paths_from_branch_diff() -> set[str]:
    out: set[str] = set(MANDATORY_PATHS)
    for ref in (ARCHIVE_TAG, SOURCE_BRANCH):
        try:
            lines = _run("git", "diff", "--name-only", f"origin/main..{ref}").splitlines()
        except subprocess.CalledProcessError:
            continue
        out |= {ln.strip() for ln in lines if ln.strip()}
    return out


def is_excluded(rel: str) -> bool:
    return bool(EXCLUDE_RE.search(rel.replace("\\", "/")))


def build_manifest() -> list[str]:
    candidates = _paths_from_status() | _paths_from_branch_diff()
    kept: list[str] = []
    for rel in sorted(candidates):
        rel = rel.lstrip("./")
        if is_excluded(rel):
            continue
        fp = VC / rel
        if fp.is_file():
            kept.append(rel)
    return kept


def main() -> int:
    manifest = build_manifest()
    if len(sys.argv) > 1 and sys.argv[1] == "--write":
        out = VC / "data/reports/git-salvage-manifest.txt"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(manifest) + ("\n" if manifest else ""), encoding="utf-8")
        print(f"wrote {len(manifest)} paths -> {out}")
    else:
        for p in manifest:
            print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
