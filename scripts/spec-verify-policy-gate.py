#!/usr/bin/env python3
"""Registry lint: no verifyScript → verifyPolicy must be explicit and enumerated."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data" / "spec-registry.json"

ALLOWED = frozenset({"defer_pdcp", "defer_m1", "not_applicable"})


def main() -> int:
    if not REGISTRY.is_file():
        print("FAIL missing spec-registry.json")
        return 1
    reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
    issues: list[str] = []
    for it in reg.get("specItems", []):
        cid = it.get("checkId", "?")
        script = it.get("verifyScript")
        if script:
            continue
        if "verifyPolicy" not in it:
            issues.append(f"{cid}: no verifyScript and missing verifyPolicy field")
            continue
        pol = it.get("verifyPolicy")
        if pol not in ALLOWED:
            issues.append(f"{cid}: invalid verifyPolicy={pol!r} allowed={sorted(ALLOWED)}")
    if issues:
        print("FAIL verifyPolicy registry lint:")
        for i in issues:
            print(" ", i)
        return 1
    print(f"PASS verifyPolicy lint items={len(reg.get('specItems', []))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
