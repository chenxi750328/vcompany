#!/usr/bin/env python3
"""健康管家 CLI — 周期巡检 / 派发前预检 / 强制自愈。

用法:
  python3 scripts/health-steward.py --cycle
  python3 scripts/health-steward.py --cycle --force
  python3 scripts/health-steward.py --preflight --route openclaw
  python3 scripts/health-steward.py --remediate
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
if str(VC / "scripts") not in sys.path:
    sys.path.insert(0, str(VC / "scripts"))

from health_steward_lib import (  # noqa: E402
    auto_remediate,
    preflight_for_route,
    run_cycle,
)


def main() -> int:
    p = argparse.ArgumentParser(description="Team/device health steward")
    p.add_argument("--cycle", action="store_true", help="periodic health cycle")
    p.add_argument("--force", action="store_true", help="ignore cycle interval")
    p.add_argument("--remediate", action="store_true", help="auto-remediate + refresh only")
    p.add_argument("--preflight", action="store_true", help="preflight for route")
    p.add_argument("--route", default="openclaw", choices=["openclaw", "bridge", "unknown"])
    p.add_argument("--json", action="store_true")
    args = p.parse_args()

    if args.cycle:
        out = run_cycle(force=args.force)
    elif args.remediate:
        out = auto_remediate()
    elif args.preflight:
        out = preflight_for_route(args.route)
    else:
        p.print_help()
        return 2

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        rf = out.get("readyForFlow", out.get("health", {}).get("readyForFlow"))
        print(f"[health-steward] readyForFlow={rf} skipped={out.get('skipped')}")
        if out.get("failed"):
            print(f"  failed={out['failed']}")
        if out.get("missing"):
            print(f"  missing={out['missing']}")
    if out.get("skipped"):
        return 0
    if args.preflight and not out.get("ok"):
        return 1
    if args.cycle and not out.get("readyForFlow"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
