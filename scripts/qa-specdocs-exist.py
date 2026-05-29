#!/usr/bin/env python3
"""spec-registry specDocs 路径存在。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REG = ROOT / "data" / "spec-registry.json"


def main() -> int:
    reg = json.loads(REG.read_text(encoding="utf-8"))
    missing = []
    for doc in reg.get("specDocs", []):
        p = ROOT / doc["path"]
        if not p.is_file():
            missing.append(doc["path"])
    if missing:
        print("FAIL missing specDocs:")
        for m in missing:
            print(" ", m)
        return 1
    print("PASS specDocs", len(reg.get("specDocs", [])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
