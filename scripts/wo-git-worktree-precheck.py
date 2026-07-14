#!/usr/bin/env python3
"""P0/P1/P2 Git worktree precheck — WO 执行前 / 换枝前机判。

对齐 plan verificationLayers.pre:
  P0-WORKTREE     pathScope 外无未 commit 变更（或整树干净）
  P1-TRUTH-SOURCE --require-tracked 路径须在 Git 可解析
  P2-BRANCH-BIND  --expect-branch 当前枝须匹配

用法:
  python3 scripts/wo-git-worktree-precheck.py --gate
  python3 scripts/wo-git-worktree-precheck.py --require-tracked scripts/wo-verify-command-lint.py --gate
  python3 scripts/wo-git-worktree-precheck.py --expect-branch feature/foo --gate
  python3 scripts/wo-git-worktree-precheck.py --path-scope scripts/ --path-scope tests/ --gate
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow `from wo_git_gate_lib import ...` when run as scripts/wo-git-*.py
_LIB = Path(__file__).resolve().parent / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from wo_git_gate_lib import (  # noqa: E402
    current_branch,
    emit_report,
    gate_report,
    is_tracked,
    list_dirty_paths,
    normalize_repo_path,
    path_in_scope,
    repo_root,
)


def run_gate(
    *,
    require_tracked: list[str],
    expect_branch: str | None,
    path_scopes: list[str],
    allow_untracked_outside_scope: bool,
) -> dict:
    checks: list[dict] = []
    failures: list[str] = []
    repo = repo_root()

    checks.append({"id": "P0-repo", "ok": True, "repo": str(repo)})

    dirty = list_dirty_paths(repo)
    changed = sorted(set(dirty["staged"]) | set(dirty["unstaged"]))
    outside = [p for p in changed if not path_in_scope(p, path_scopes)] if path_scopes else changed
    untracked_outside: list[str] = []
    if path_scopes and allow_untracked_outside_scope:
        untracked_outside = [p for p in dirty["untracked"] if not path_in_scope(p, path_scopes)]
    elif not path_scopes:
        untracked_outside = dirty["untracked"]

    p0_ok = not outside and (allow_untracked_outside_scope or not untracked_outside)
    checks.append(
        {
            "id": "P0-WORKTREE",
            "ok": p0_ok,
            "pathScopes": path_scopes or None,
            "dirtyOutsideScope": outside,
            "untrackedOutsideScope": untracked_outside if path_scopes else dirty["untracked"],
            "dirtyInScope": [p for p in changed if path_scopes and path_in_scope(p, path_scopes)],
        }
    )
    if not p0_ok:
        if outside:
            failures.append(f"P0-WORKTREE: uncommitted changes outside pathScope: {outside}")
        if untracked_outside and not allow_untracked_outside_scope:
            failures.append(f"P0-WORKTREE: untracked files outside pathScope: {untracked_outside}")
        if not path_scopes and dirty["untracked"]:
            failures.append(f"P0-WORKTREE: untracked files present: {dirty['untracked']}")

    for raw in require_tracked:
        try:
            rel = normalize_repo_path(repo, raw)
        except ValueError as e:
            checks.append({"id": f"P1-tracked:{raw}", "ok": False})
            failures.append(str(e))
            continue
        ok = is_tracked(repo, rel)
        checks.append({"id": f"P1-TRUTH-SOURCE:{rel}", "ok": ok, "path": rel})
        if not ok:
            failures.append(f"P1-TRUTH-SOURCE: not git-tracked: {rel}")

    if expect_branch:
        branch = current_branch(repo)
        ok = branch == expect_branch
        checks.append({"id": "P2-BRANCH-BIND", "ok": ok, "branch": branch, "expect": expect_branch})
        if not ok:
            failures.append(f"P2-BRANCH-BIND: on {branch!r}, expected {expect_branch!r}")

    return gate_report(not failures, checks, failures)


def main() -> int:
    ap = argparse.ArgumentParser(description="Git worktree precheck (P0/P1/P2)")
    ap.add_argument("--gate", action="store_true", help="exit 1 on failure")
    ap.add_argument(
        "--require-tracked",
        action="append",
        default=[],
        metavar="PATH",
        help="path must be git-tracked (repeatable)",
    )
    ap.add_argument("--expect-branch", metavar="NAME", help="P2: current branch must match")
    ap.add_argument(
        "--path-scope",
        action="append",
        default=[],
        metavar="PREFIX",
        help="allowed dirty/untracked prefix (repeatable); default=whole tree must be clean",
    )
    ap.add_argument(
        "--allow-untracked-outside-scope",
        action="store_true",
        help="with --path-scope, ignore untracked files outside scope",
    )
    args = ap.parse_args()

    report = run_gate(
        require_tracked=args.require_tracked,
        expect_branch=args.expect_branch,
        path_scopes=args.path_scope,
        allow_untracked_outside_scope=args.allow_untracked_outside_scope,
    )
    return emit_report(report, args.gate)


if __name__ == "__main__":
    raise SystemExit(main())
