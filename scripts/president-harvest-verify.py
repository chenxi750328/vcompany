#!/usr/bin/env python3
"""总裁台 harvest 机械验证 — 口试/投递前必跑。

用法:
  python3 scripts/president-harvest-verify.py
  python3 scripts/president-harvest-verify.py --gate
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[1]
if str(VC / "scripts") not in sys.path:
    sys.path.insert(0, str(VC / "scripts"))

from president_harvest_verify_lib import run_president_harvest_verify  # noqa: E402


def main(argv: list[str]) -> int:
    report = run_president_harvest_verify()
    if "--json" in argv:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if report.get("ok") else "FAIL"
        print(f"[president-harvest-verify] {status}")
        for msg in report.get("failures") or []:
            print(f"  - {msg}")
    if "--gate" in argv and not report.get("ok"):
        return 1
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
