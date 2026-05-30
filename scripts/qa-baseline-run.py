#!/usr/bin/env python3
"""QA 地基门禁一键跑 — 首版 V1R100 基线（非 Cxx 特性）。

Usage:
  python3 scripts/qa-baseline-run.py              # default: --tier ci
  python3 scripts/qa-baseline-run.py --tier ci
  python3 scripts/qa-baseline-run.py --tier pre_sign
  python3 scripts/qa-baseline-run.py --tier all_local  # ci + pre_sign
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "data" / "qa-gate-baseline.json"


def run_gate(gate: dict) -> tuple[str, str]:
    script = gate.get("script", "")
    sp = ROOT / script
    if script.endswith(".sh"):
        cmd = ["bash", str(sp)]
    else:
        cmd = [sys.executable, str(sp)]
    cmd.extend(gate.get("args") or [])
    if gate.get("id") == "G-SPAWN-ACCESS":
        return "skip", "SKIP pre_spawn (needs --agent-id + gateway)"
    if gate.get("id") == "G-SPEC-PLAN-ATTACH":
        return "skip", "SKIP pre_sign (add --expect-from TR1-评审记录.md at VP sign)"
    if not sp.is_file():
        return "fail", f"missing script {script}"
    r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    out = (r.stdout or "") + (r.stderr or "")
    snippet = out.strip().splitlines()[-1] if out.strip() else f"exit={r.returncode}"
    if r.returncode == 0:
        return "pass", snippet[:200]
    if r.returncode == 2:
        return "warn", snippet[:200]
    return "fail", snippet[:200]


def main() -> int:
    p = argparse.ArgumentParser(description="Run QA gate baseline")
    p.add_argument("--tier", default="ci", help="ci | pre_sign | pre_spawn | runtime | all_local")
    p.add_argument("--json", action="store_true")
    args = p.parse_args()

    if not BASELINE.is_file():
        print("FAIL missing qa-gate-baseline.json", file=sys.stderr)
        return 2

    data = json.loads(BASELINE.read_text(encoding="utf-8"))
    tiers = {args.tier}
    if args.tier == "all_local":
        tiers = {"ci", "pre_sign"}

    results = []
    failed = 0
    skipped = 0
    warned = 0
    for gate in data.get("gates", []):
        if gate.get("tier") not in tiers:
            continue
        status, msg = run_gate(gate)
        if status == "skip":
            skipped += 1
        elif status == "warn":
            warned += 1
        elif status == "fail":
            failed += 1
        results.append({"id": gate["id"], "status": status, "detail": msg})
        if not args.json:
            icon = {"pass": "✓", "fail": "✗", "skip": "○", "warn": "△"}[status]
            print(f"{icon} {gate['id']}: {msg}")

    summary = {
        "ok": failed == 0,
        "tier": args.tier,
        "failed": failed,
        "warned": warned,
        "skipped": skipped,
        "results": results,
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"--- QA baseline tier={args.tier} failed={failed} warned={warned} skipped={skipped}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
