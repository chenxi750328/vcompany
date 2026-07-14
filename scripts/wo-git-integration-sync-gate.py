#!/usr/bin/env python3
"""Post · V1G-SYNC — integration 枝 HEAD 祖先链含本 WO feature 枝交付 commit。

用法:
  python3 scripts/wo-git-integration-sync-gate.py --wo WO-DEV-PRESIDENT-CONSOLE-JS-01 --gate
  python3 scripts/wo-git-integration-sync-gate.py --wo WO-BOOT --after-wo WO-JS --gate
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

_LIB = Path(__file__).resolve().parent / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from wo_git_gate_lib import emit_report, gate_report, git_cmd, load_wo, repo_root  # noqa: E402

DEFAULT_INTEGRATION_BRANCH = "integration/m0-runtime"
DEFAULT_INTEGRATION_WORKTREE = Path("/home/cx/.cursor/worktrees/integration-m0-runtime")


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


def _is_ancestor(repo: Path, commit: str, branch: str) -> bool:
    p = git_cmd(repo, "merge-base", "--is-ancestor", commit, branch, check=False)
    return p.returncode == 0


def run_gate(wo_id: str, after_wo: str | None, integration_branch: str) -> dict:
    checks: list[dict] = []
    failures: list[str] = []
    wo, _ = load_wo(wo_id)
    wid = wo.get("id") or wo_id
    gs = wo.get("gitStrategy") or {}
    feature_branch = (gs.get("featureBranch") or "").strip()
    repo = repo_root()

    if not feature_branch:
        failures.append("gitStrategy.featureBranch missing")
        return gate_report(False, checks, failures)

    commits = _wo_commits(repo, feature_branch, wid)
    checks.append({"id": "feature-commits", "ok": bool(commits), "branch": feature_branch, "count": len(commits)})
    if not commits:
        failures.append(f"V1G-SYNC: no [{wid}] commits on {feature_branch!r}")
        return gate_report(False, checks, failures)

    target = integration_branch
    if DEFAULT_INTEGRATION_WORKTREE.is_dir():
        try:
            wt_repo = repo_root(DEFAULT_INTEGRATION_WORKTREE)
            p = git_cmd(wt_repo, "rev-parse", "--abbrev-ref", "HEAD", check=False)
            if p.returncode == 0:
                target = p.stdout.strip()
                checks.append({"id": "integration-worktree", "ok": True, "branch": target, "path": str(wt_repo)})
        except RuntimeError:
            pass

    missing: list[str] = []
    for c in commits:
        ok = _is_ancestor(repo, c, target)
        checks.append({"id": f"ancestor:{c[:8]}", "ok": ok, "commit": c, "integration": target})
        if not ok:
            missing.append(c[:12])

    if missing:
        failures.append(f"V1G-SYNC: integration {target!r} missing ancestor commits: {missing}")

    if after_wo:
        pre_wo, _ = load_wo(after_wo)
        pre_id = pre_wo.get("id") or after_wo
        pre_branch = (pre_wo.get("gitStrategy") or {}).get("featureBranch") or ""
        pre_commits = _wo_commits(repo, pre_branch, pre_id) if pre_branch else []
        if pre_commits:
            pre_tip = pre_commits[0]
            post_tip = commits[0]
            order_ok = _is_ancestor(repo, pre_tip, post_tip) or pre_tip == post_tip
            checks.append({"id": "after-wo-order", "ok": order_ok, "afterWo": pre_id})
            if not order_ok:
                failures.append(f"V1G-SYNC: {wid} not after {pre_id} in history")

    return gate_report(not failures, checks, failures)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wo", required=True)
    ap.add_argument("--after-wo", default=None, help="prior WO that must precede in history")
    ap.add_argument("--integration-branch", default=DEFAULT_INTEGRATION_BRANCH)
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args()
    try:
        report = run_gate(args.wo, args.after_wo, args.integration_branch)
    except (FileNotFoundError, RuntimeError) as e:
        report = gate_report(False, [], [str(e)])
    return emit_report(report, args.gate)


if __name__ == "__main__":
    raise SystemExit(main())
