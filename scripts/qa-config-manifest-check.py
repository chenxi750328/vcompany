#!/usr/bin/env python3
"""config-manifest.json 登记路径存在性检查。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "config-manifest.json"


def main() -> int:
    if not MANIFEST.is_file():
        print("FAIL missing config-manifest.json")
        return 1
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    missing: list[str] = []
    for grp in data.get("groups", []):
        for item in grp.get("items", []):
            rel = item.get("path")
            if not rel:
                continue
            rel = rel.split("#")[0]
            p = ROOT / rel
            if item.get("optional") and not p.is_file():
                continue
            if not p.is_file() and not p.is_dir():
                missing.append(rel)
    if missing:
        print("FAIL missing paths:")
        for m in missing:
            print(" ", m)
        return 1
    print(f"PASS config-manifest {sum(len(g.get('items', [])) for g in data.get('groups', []))} items")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
