#!/usr/bin/env python3
"""Post · V5 — origin/main 祖先链含本 WO feature 枝交付 commit（B07 可 defer）。

用法:
  python3 scripts/wo-git-main-merge-gate.py --wo WO-DEV-PRESIDENT-CONSOLE-JS-01 --gate
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

_LIB = Path(__file__).resolve().parent / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from wo_git_gate_lib import emit_report, gate_report, git_cmd, load_wo, repo_root  # noqa: E402


def _wo_commits(repo: Path, branch: str, wo_id: str) -> list[str]:
    tag = f"[{wo_id}]"
    p = git_cmd(
        repo,
        "log",
        branch,
        f"--grep={tag}",
        "--format=%H",
        check=False,
    )
    if p.returncode != 0:
        return []
    return [h for h in p.stdout.strip().splitlines() if h]


def _is_ancestor(repo: Path, commit: str, ref: str) -> bool:
    p = git_cmd(repo, "merge-base", "--is-ancestor", commit, ref, check=False)
    return p.returncode == 0


def run_gate(wo_id: str, main_ref: str) -> dict:
    checks: list[dict] = []
    failures: list[str] = []
    wo, _ = load_wo(wo_id)
    wid = wo.get("id") or wo_id
    gs = wo.get("gitStrategy") or {}
    feature_branch = (gs.get("featureBranch") or "").strip()
    repo = repo_root()

    git_cmd(repo, "fetch", "origin", "main", check=False)

    if not feature_branch:
        failures.append("gitStrategy.featureBranch missing")
        return gate_report(False, checks, failures)

    commits = _wo_commits(repo, feature_branch, wid)
    checks.append({"id": "feature-commits", "ok": bool(commits), "branch": feature_branch, "count": len(commits)})
    if not commits:
        failures.append(f"V5: no [{wid}] commits on {feature_branch!r}")
        return gate_report(False, checks, failures)

    missing: list[str] = []
    for c in commits:
        ok = _is_ancestor(repo, c, main_ref)
        checks.append({"id": f"main-ancestor:{c[:8]}", "ok": ok, "commit": c, "mainRef": main_ref})
        if not ok:
            missing.append(c[:12])

    if missing:
        failures.append(f"V5: {main_ref!r} missing WO commits: {missing}")

    return gate_report(not failures, checks, failures)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wo", required=True)
    ap.add_argument("--main-ref", default="origin/main")
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args()
    try:
        report = run_gate(args.wo, args.main_ref)
    except (FileNotFoundError, RuntimeError) as e:
        report = gate_report(False, [], [str(e)])
    return emit_report(report, args.gate)


if __name__ == "__main__":
    raise SystemExit(main())
