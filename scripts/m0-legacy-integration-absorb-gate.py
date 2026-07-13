#!/usr/bin/env python3
"""Gate: legacy 枝缺量 commit 已合 integration + main 领先 commit 已回灌。"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from vcompany_paths import VC

DEFAULT_REGISTRY = VC / "data/ops/m0-legacy-pr-remediation-registry-v1.json"


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _rev_count(cwd: Path, left: str, right: str) -> int | None:
    p = _git(cwd, "rev-list", "--count", f"{left}..{right}")
    if p.returncode != 0:
        return None
    try:
        return int((p.stdout or "0").strip())
    except ValueError:
        return None


def _branch_exists(cwd: Path, ref: str) -> bool:
    p = _git(cwd, "rev-parse", "--verify", ref)
    return p.returncode == 0


def run_gate(*, registry_path: Path) -> dict:
    reg = json.loads(registry_path.read_text(encoding="utf-8"))
    checkout = Path(reg.get("integrationCheckoutDir") or "")
    if not checkout.is_dir():
        return {"ok": False, "error": f"integrationCheckoutDir missing: {checkout}"}

    integration_ref = reg.get("integrationBranch") or "integration/m0-runtime"
    main_cfg = reg.get("mainLeadIntegrationCommits") or {}
    main_ref = main_cfg.get("mainRef") or "origin/main"

    _git(checkout, "fetch", "origin", "main", integration_ref.split("/")[-1])

    legacy_rows = []
    failed: list[str] = []

    for item in reg.get("legacyPrTargets") or []:
        branch = item.get("branch") or ""
        pr = item.get("pr")
        expected = int(item.get("expectedMissingCommitsOnIntegration", 0))
        if not branch:
            continue
        if not _branch_exists(checkout, branch):
            failed.append(f"PR #{pr}: branch {branch!r} not found")
            legacy_rows.append({"pr": pr, "branch": branch, "missing": None, "ok": False})
            continue
        missing = _rev_count(checkout, integration_ref, branch)
        ok = missing is not None and missing == expected
        if not ok:
            failed.append(f"PR #{pr} {branch}: missing={missing} expected={expected}")
        legacy_rows.append({"pr": pr, "branch": branch, "missing": missing, "expected": expected, "ok": ok})

    main_missing = _rev_count(checkout, integration_ref, main_ref)
    main_expected = int(main_cfg.get("expectedMissingOnIntegration", 0))
    main_ok = main_missing is not None and main_missing == main_expected
    if not main_ok:
        failed.append(f"main→integration: missing={main_missing} expected={main_expected}")

    integration_ahead = _rev_count(checkout, main_ref, integration_ref)

    symmetric = {
        "mainNotInIntegration": main_missing,
        "integrationNotInMain": integration_ahead,
        "mainBackfillOk": main_ok,
    }

    return {
        "ok": not failed,
        "registry": str(registry_path.relative_to(VC)),
        "checkoutDir": str(checkout),
        "integrationRef": integration_ref,
        "mainRef": main_ref,
        "legacyPrTargets": legacy_rows,
        "symmetricDiff": symmetric,
        "failed": failed,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    args = ap.parse_args()

    if not args.gate:
        ap.print_help()
        return 2

    result = run_gate(registry_path=Path(args.registry))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
