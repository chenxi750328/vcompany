#!/usr/bin/env python3
"""Check file contains substring."""
import sys
from pathlib import Path

if len(sys.argv) < 3:
    print("usage: spec-verify-file-contains.py <file> <needle>", file=sys.stderr)
    sys.exit(2)
path = Path(sys.argv[1])
needle = sys.argv[2]
text = path.read_text(encoding="utf-8")
if needle not in text:
    print("FAIL", path, "missing", repr(needle))
    sys.exit(1)
print("PASS contains", needle)
sys.exit(0)
