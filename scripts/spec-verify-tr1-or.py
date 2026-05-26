#!/usr/bin/env python3
"""Verify tr1-or-list.json parses and has required ORs."""
import json
import sys
from pathlib import Path

p = Path(__file__).resolve().parents[1] / "data" / "tr1-or-list.json"
data = json.loads(p.read_text(encoding="utf-8"))
required = {"OR-VC-001", "OR-TB-001", "OR-DFX-001", "OR-EVOL-001"}
found = {o["orId"] for o in data.get("ors", [])}
missing = required - found
if missing:
    print("FAIL missing ORs:", sorted(missing))
    sys.exit(1)
print("PASS tr1-or-list", len(data.get("ors", [])), "ors")
sys.exit(0)
