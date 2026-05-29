#!/usr/bin/env python3
"""Verify TR1-attached plan fingerprints match current registry/plan file."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data" / "spec-registry.json"
RUNS = ROOT / "data" / "spec-runs"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_plan(release: str, plan_path: Path | None) -> dict:
    p = plan_path or RUNS / f"plan-{release}.json"
    if not p.is_file():
        raise SystemExit(f"missing plan file: {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def registry_hash() -> str:
    return sha256_bytes(REGISTRY.read_bytes())


def parse_expect_from_md(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    out: dict[str, str] = {}
    for key in ("releaseId", "registrySha256", "planSha256"):
        m = re.search(rf"{key}\s*[:=]\s*`?([a-f0-9]{{64}}|[\w-]+)`?", text, re.I)
        if m:
            out[key] = m.group(1).strip()
    return out


def planned_issues(plan: dict) -> list[str]:
    """Mechanical TR1 sign block: blocked plan or failed verify preflight."""
    issues: list[str] = []
    if plan.get("status") == "blocked":
        issues.append("plan status=blocked — VP TR1 sign rejected (fix verify preflight first)")
    if plan.get("verifyPreflightOk") is False:
        issues.append("verifyPreflightOk=false — mechanical No-Go for TR1 sign")
    fails = [r for r in plan.get("verifyPreflight", []) if r.get("status") == "fail"]
    if fails:
        issues.append(f"verifyPreflight fail count={len(fails)}: " + ", ".join(r["checkId"] for r in fails[:3]))
    return issues


def main() -> int:
    p = argparse.ArgumentParser(description="Gate TR1 plan attachment fingerprints")
    p.add_argument("--release", default="tr1-20260527")
    p.add_argument("--plan", type=Path, help="plan json path")
    p.add_argument("--expect-registry", help="expected registrySha256")
    p.add_argument("--expect-plan", help="expected planSha256")
    p.add_argument("--expect-from", type=Path, help="parse hashes from TR1 record md")
    p.add_argument(
        "--require-planned",
        action="store_true",
        help="fail if plan status=blocked or verifyPreflightOk=false (TR1 VP sign hook)",
    )
    p.add_argument("--json", action="store_true")
    args = p.parse_args()

    plan = load_plan(args.release, args.plan)
    cur_reg = registry_hash()
    issues: list[str] = []

    exp: dict[str, str] = {}
    if args.expect_from:
        exp = parse_expect_from_md(args.expect_from)
    if args.expect_registry:
        exp["registrySha256"] = args.expect_registry
    if args.expect_plan:
        exp["planSha256"] = args.expect_plan

    if exp.get("registrySha256") and exp["registrySha256"] != cur_reg:
        issues.append(f"registrySha256 mismatch: record={exp['registrySha256'][:16]}… current={cur_reg[:16]}…")
    if exp.get("planSha256") and exp["planSha256"] != plan.get("planSha256"):
        issues.append(f"planSha256 mismatch vs plan file")
    if exp.get("registrySha256") and exp["registrySha256"] != plan.get("registrySha256"):
        issues.append("plan file registrySha256 != record (stale plan file)")

    if args.require_planned:
        issues.extend(planned_issues(plan))

    out = {
        "ok": len(issues) == 0,
        "releaseId": args.release,
        "planStatus": plan.get("status"),
        "verifyPreflightOk": plan.get("verifyPreflightOk"),
        "currentRegistrySha256": cur_reg,
        "planRegistrySha256": plan.get("registrySha256"),
        "planSha256": plan.get("planSha256"),
        "itemCount": plan.get("itemCount"),
        "issues": issues,
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("OK" if out["ok"] else "FAIL")
        for i in issues:
            print(" ", i)
        if not exp:
            print(" hint: pass --expect-from TR1记录.md or --expect-registry/--expect-plan")
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
