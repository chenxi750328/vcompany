#!/usr/bin/env python3
"""L3：实现与部署 — Adapter 代码、分包路径、BOM 登记是否存在（首版诚实 gate）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "data/arch-contract-baseline.json"
SCOPE = ROOT / "data/delivery-scope-v1.json"
ADAPTER_CANDIDATES = [
    ROOT / "scripts/openclaw_spawn_adapter.py",
    ROOT / "scripts/runtime_adapter.py",
]


def adapter_delivery_status() -> str | None:
    """Return item status for UND-ADAPTER-IMPL if registered in delivery scope."""
    if not SCOPE.is_file():
        return None
    data = json.loads(SCOPE.read_text(encoding="utf-8"))
    for item in data.get("items", []):
        if item.get("id") == "UND-ADAPTER-IMPL":
            return item.get("status")
    return None


def main() -> int:
    if not BASELINE.is_file():
        print("FAIL missing arch-contract-baseline.json")
        return 1
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    dev = base.get("developmentView", {})
    issues: list[str] = []
    warnings: list[str] = []

    if not any(p.is_file() for p in ADAPTER_CANDIDATES):
        adapter_st = adapter_delivery_status()
        if adapter_st in ("undelivered", "held"):
            print(f"PASS L3 adapter undelivered (scope={adapter_st}) — 允许未交付")
        else:
            warnings.append("L3: OpenClawSpawnAdapter 实现代码尚未合入（须登记 undelivered 或交付）")

    for rel in dev.get("schemaPaths", []):
        if not (ROOT / rel).is_file():
            issues.append(f"missing schema {rel}")

    for unit in dev.get("deployUnits", []):
        if unit.get("external"):
            continue
        p = ROOT / unit.get("path", "")
        if not p.is_file():
            issues.append(f"missing deploy unit {unit.get('id')}: {unit.get('path')}")

    for rel in dev.get("subpackage", []):
        p = ROOT / rel
        if not p.exists():
            warnings.append(f"subpackage path missing: {rel}")

    if issues:
        print("FAIL L3 implementation/deploy:")
        for i in issues:
            print(" ", i)
        return 1
    for w in warnings:
        print("WARN", w)
    if warnings:
        print("PASS L3 partial (implementation deferred)")
        return 2  # warn exit for sync to show yellow
    print("PASS L3 implementation paths")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
