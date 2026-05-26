#!/usr/bin/env python3
"""Lightweight JSON schema file check (TR1: syntax only)."""
import json
import sys
from pathlib import Path

if len(sys.argv) < 2:
    print("usage: spec-verify-schema.py <schema.json>", file=sys.stderr)
    sys.exit(2)
path = Path(sys.argv[1])
if not path.is_file():
    print("FAIL not found", path)
    sys.exit(1)
json.loads(path.read_text(encoding="utf-8"))
print("PASS json ok", path)
sys.exit(0)
