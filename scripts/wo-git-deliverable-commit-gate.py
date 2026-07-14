#!/usr/bin/env python3
"""Post · V0-COMMIT — feature 枝交付 commit 含 pathScope 且 message 含 [WO-ID]。

用法:
  python3 scripts/wo-git-deliverable-commit-gate.py --wo WO-DEV-PRESIDENT-CONSOLE-JS-01 --gate
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

_LIB = Path(__file__).resolve().parent / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from wo_git_gate_lib import emit_report, gate_report, git_cmd, load_wo, repo_root  # noqa: E402


def _wo_tag(wo_id: str) -> str:
    return f"[{wo_id}]"


def _commits_on_branch(repo: Path, branch: str, wo_id: str) -> list[str]:
    p = git_cmd(
        repo,
        "log",
        branch,
        f"--grep={_wo_tag(wo_id)}",
        "--format=%H",
        check=False,
    )
    if p.returncode != 0:
        return []
    return [h for h in p.stdout.strip().splitlines() if h]


def _commit_touches_scope(repo: Path, commit: str, scope_prefixes: list[str]) -> bool:
    p = git_cmd(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", commit, check=False)
    if p.returncode != 0:
        return False
    files = [f for f in p.stdout.strip().splitlines() if f]
    for f in files:
        for prefix in scope_prefixes:
            prefix = prefix.rstrip("/")
            if f == prefix or f.startswith(prefix + "/"):
                return True
    return False


def run_gate(wo_id: str) -> dict:
    checks: list[dict] = []
    failures: list[str] = []
    wo, wo_path = load_wo(wo_id)
    wid = wo.get("id") or wo_id
    gs = wo.get("gitStrategy") or {}
    feature_branch = (gs.get("featureBranch") or "").strip()
    path_scope = list(gs.get("pathScope") or [])

    checks.append({"id": "load-wo", "ok": True, "path": str(wo_path), "woId": wid})

    if not feature_branch:
        failures.append("gitStrategy.featureBranch missing")
        return gate_report(False, checks, failures)

    repo = repo_root()
    commits = _commits_on_branch(repo, feature_branch, wid)
    checks.append(
        {
            "id": "V0-COMMIT-search",
            "ok": bool(commits),
            "branch": feature_branch,
            "commits": commits[:5],
            "grep": _wo_tag(wid),
        }
    )
    if not commits:
        failures.append(f"V0-COMMIT: no commit on {feature_branch!r} with {_wo_tag(wid)}")
        return gate_report(False, checks, failures)

    scoped = [c for c in commits if _commit_touches_scope(repo, c, path_scope)]
    ok = bool(scoped)
    checks.append(
        {
            "id": "V0-COMMIT-scope",
            "ok": ok,
            "pathScope": path_scope,
            "matchingCommits": scoped[:5],
        }
    )
    if not ok:
        failures.append(
            f"V0-COMMIT: commits with {_wo_tag(wid)} do not touch gitStrategy.pathScope"
        )

    for c in scoped[:3]:
        subj = git_cmd(repo, "log", "-1", "--format=%s", c, check=False).stdout.strip()
        if _wo_tag(wid) not in subj and wid not in subj:
            failures.append(f"V0-COMMIT: {c[:8]} subject missing WO tag: {subj!r}")

    return gate_report(not failures, checks, failures)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wo", required=True, help="WO id or path to WO json")
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args()
    try:
        report = run_gate(args.wo)
    except (FileNotFoundError, RuntimeError) as e:
        report = gate_report(False, [], [str(e)])
    return emit_report(report, args.gate)


if __name__ == "__main__":
    raise SystemExit(main())
