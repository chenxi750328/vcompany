#!/usr/bin/env python3
"""交付范围门禁：已交付项必须与架构一致；未交付项须登记，禁止 silent 不一致。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCOPE = ROOT / "data/delivery-scope-v1.json"
ARCH_BASE = ROOT / "data/arch-contract-baseline.json"


def check_delivered_artifacts(item: dict) -> list[str]:
    issues = []
    for rel in item.get("artifacts") or []:
        p = ROOT / rel
        if rel.endswith("/"):
            if not p.is_dir():
                issues.append(f"delivered missing dir: {rel}")
        elif not p.is_file():
            issues.append(f"delivered missing file: {rel}")
    return issues


def run_arch_gates_for_delivered() -> list[str]:
    issues = []
    checks = [
        ("L1", "scripts/qa-arch-doc-l1.py"),
        ("L2", "scripts/qa-arch-contract-l2.py"),
    ]
    for label, script in checks:
        sp = ROOT / script
        if not sp.is_file():
            issues.append(f"missing gate {script}")
            continue
        r = subprocess.run([sys.executable, str(sp)], cwd=str(ROOT), capture_output=True, text=True)
        if r.returncode != 0:
            issues.append(f"delivered arch {label} FAIL: {(r.stdout or r.stderr or '').strip().splitlines()[-1]}")
    return issues


def main() -> int:
    if not SCOPE.is_file():
        print("FAIL missing delivery-scope-v1.json")
        return 1

    data = json.loads(SCOPE.read_text(encoding="utf-8"))
    issues: list[str] = []
    undelivered_ids = []
    delivered_ids = []

    for item in data.get("items", []):
        st = item.get("status")
        iid = item.get("id", "?")
        if st == "delivered":
            delivered_ids.append(iid)
            issues.extend(check_delivered_artifacts(item))
        elif st in ("undelivered", "held"):
            undelivered_ids.append(iid)
            if not item.get("plannedIn") and not item.get("heldUntil"):
                issues.append(f"{iid}: undelivered/held must have plannedIn or heldUntil")
        else:
            issues.append(f"{iid}: unknown status {st}")

    issues.extend(run_arch_gates_for_delivered())

    # L3: only strict for delivered code items that claim adapter
    for item in data.get("items", []):
        if item.get("id") == "UND-ADAPTER-IMPL" and item.get("status") == "undelivered":
            for rel in item.get("artifacts") or []:
                if (ROOT / rel).is_file():
                    issues.append(
                        f"INCONSISTENCY: {rel} exists but scope says undelivered — "
                        "move to delivered or remove file"
                    )

    if issues:
        print("FAIL delivery-scope:")
        for i in issues:
            print(" ", i)
        return 1

    print(
        f"PASS delivery-scope delivered={len(delivered_ids)} "
        f"undelivered_or_held={len(undelivered_ids)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
