#!/usr/bin/env python3
"""TR1/M1: if spec-registry.json drifted vs attached plan, fail (re-run plan --write).

Does NOT require bump releaseId during TR1 prep — only registrySha256 sync.
PDCP+ publish bump: see docs/03-ipd/TR1-规范注册与执行落地_V1.md §4.1
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data" / "spec-registry.json"
DEFAULT_RELEASE = "tr1-20260527"
DEFAULT_PLAN = ROOT / "data" / "spec-runs" / f"plan-{DEFAULT_RELEASE}.json"


def registry_sha256() -> str:
    return hashlib.sha256(REGISTRY.read_bytes()).hexdigest()


def git_changed(paths: list[str], base: str = "HEAD") -> bool:
    try:
        r = subprocess.run(
            ["git", "diff", "--name-only", base, "--", *paths],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        return bool(r.stdout.strip())
    except OSError:
        return False


def main() -> int:
    p = argparse.ArgumentParser(description="Registry vs plan fingerprint gate")
    p.add_argument("--release", default=DEFAULT_RELEASE)
    p.add_argument("--plan", type=Path, default=DEFAULT_PLAN)
    p.add_argument("--git-base", default="", help="if set, only run when registry changed in diff")
    p.add_argument("--json", action="store_true")
    args = p.parse_args()

    if args.git_base and not git_changed(["data/spec-registry.json"], args.git_base):
        out = {"ok": True, "skipped": True, "reason": "registry unchanged in diff"}
        print(json.dumps(out, ensure_ascii=False, indent=2) if args.json else "OK skip (registry unchanged)")
        return 0

    cur = registry_sha256()
    issues: list[str] = []

    if not REGISTRY.is_file():
        issues.append("missing data/spec-registry.json")
    if not args.plan.is_file():
        issues.append(f"missing plan file {args.plan} — run: spec-run.py plan --release {args.release} --write")
    else:
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
        pinned = plan.get("registrySha256")
        if pinned != cur:
            issues.append(
                f"registrySha256 mismatch: plan={str(pinned)[:16]}… current={cur[:16]}… "
                f"→ python3 scripts/spec-run.py plan --release {args.release} --write"
            )

    out = {
        "ok": len(issues) == 0,
        "releaseId": args.release,
        "currentRegistrySha256": cur,
        "planPath": str(args.plan.relative_to(ROOT)),
        "issues": issues,
        "note": "TR1: re-plan + 勘误; PDCP+: bump release via publish",
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("OK" if out["ok"] else "FAIL")
        for i in issues:
            print(" ", i)
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
