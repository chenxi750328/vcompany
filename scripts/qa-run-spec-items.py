#!/usr/bin/env python3
"""Run all specItems verifyScript entries from spec-registry."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REG = ROOT / "data" / "spec-registry.json"


def main() -> int:
    reg = json.loads(REG.read_text(encoding="utf-8"))
    failed = 0
    for it in reg.get("specItems", []):
        script = it.get("verifyScript")
        if not script:
            continue
        sp = ROOT / script
        args = [sys.executable, str(sp)] + list(it.get("verifyArgs") or [])
        print(f"→ {it.get('checkId')} {' '.join(args[2:])}")
        r = subprocess.run(args, cwd=str(ROOT))
        if r.returncode != 0:
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
