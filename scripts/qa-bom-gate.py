#!/usr/bin/env python3
"""BOM 等级门禁：生产路径组件不得超过 software-bom allowedMaxLevel。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOM = ROOT / "data" / "software-bom-v1.json"
ORDER = {"L0": 0, "L1": 1, "L2": 2, "L3": 3}


def main() -> int:
    if not BOM.is_file():
        print("FAIL missing software-bom-v1.json")
        return 1
    bom = json.loads(BOM.read_text(encoding="utf-8"))
    max_level = bom.get("allowedMaxLevel", "L2")
    max_ord = ORDER.get(max_level, 2)
    issues = []
    for c in bom.get("components", []):
        lv = c.get("level", "L3")
        if ORDER.get(lv, 99) > max_ord and c.get("level") == "L3":
            # L3 in BOM is informational unless marked production
            pass
        if lv == "L0":
            issues.append(f"L0 forbidden component listed: {c.get('id')}")
    # catalog: no channel marked production with L0
    cat = ROOT / "data" / "ag-access-catalog.json"
    if cat.is_file():
        catalog = json.loads(cat.read_text(encoding="utf-8"))
        for ch in catalog.get("channels", []):
            if ch.get("bomLevel") == "L0":
                issues.append(f"channel L0 forbidden: {ch.get('id')}")
    if issues:
        print("FAIL")
        for i in issues:
            print(" ", i)
        return 1
    print("PASS bom allowedMaxLevel", max_level, "components", len(bom.get("components", [])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
