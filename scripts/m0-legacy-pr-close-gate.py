#!/usr/bin/env python3
"""Gate: legacy feature→main PR 须 CLOSED 且未 MERGED（B-07 F2 改道裁定）。"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from vcompany_paths import VC

DEFAULT_REGISTRY = VC / "data/ops/m0-legacy-pr-remediation-registry-v1.json"


def _gh_pr(pr: int) -> dict | None:
    p = subprocess.run(
        [
            "gh",
            "pr",
            "view",
            str(pr),
            "--json",
            "number,state,mergedAt,closedAt,headRefName,baseRefName",
        ],
        cwd=VC,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if p.returncode != 0:
        err = (p.stderr or p.stdout or "").strip()
        if "Could not find pull request" in err or "not found" in err.lower():
            return None
        return {"number": pr, "error": err[:200], "state": "ERROR"}
    return json.loads(p.stdout)


def run_gate(*, registry_path: Path) -> dict:
    reg = json.loads(registry_path.read_text(encoding="utf-8"))
    targets = list(reg.get("legacyPrCloseTargets") or [])
    for opt in reg.get("optionalPrCloseTargets") or []:
        pr = int(opt.get("pr") or 0)
        if not pr:
            continue
        info = _gh_pr(pr)
        if info and info.get("state") == "OPEN":
            targets.append(opt)

    rows = []
    failed: list[str] = []
    open_count = 0

    for item in targets:
        pr = int(item.get("pr") or 0)
        if not pr:
            continue
        info = _gh_pr(pr)
        if info is None:
            row = {
                "pr": pr,
                "branch": item.get("branch"),
                "state": "NOT_FOUND",
                "mergedAt": None,
                "ok": True,
                "note": "PR 不存在 · 跳过",
            }
            rows.append(row)
            continue

        if info.get("error"):
            failed.append(f"PR #{pr}: gh error {info['error']}")
            rows.append({"pr": pr, "state": "ERROR", "ok": False, "error": info["error"]})
            continue

        state = info.get("state") or "UNKNOWN"
        merged_at = info.get("mergedAt")
        ok = state == "CLOSED" and not merged_at
        if state == "OPEN":
            open_count += 1
        if state == "MERGED" or merged_at:
            failed.append(f"PR #{pr}: MERGED (mergedAt={merged_at})")
        elif state != "CLOSED":
            failed.append(f"PR #{pr}: state={state}")

        rows.append(
            {
                "pr": pr,
                "branch": info.get("headRefName") or item.get("branch"),
                "baseRefName": info.get("baseRefName"),
                "state": state,
                "mergedAt": merged_at,
                "closedAt": info.get("closedAt"),
                "ok": ok,
            }
        )

    return {
        "ok": not failed,
        "registry": str(registry_path.relative_to(VC)),
        "openCount": open_count,
        "rows": rows,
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
