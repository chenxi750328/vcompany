#!/usr/bin/env python3
"""M0 integration runtime bootstrap (ExecStartPre stub)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from vcompany_paths import bootstrap_deploy_env  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--skip-health", action="store_true")
    args = p.parse_args()
    boot = bootstrap_deploy_env()
    if boot.get("profileError"):
        print(f"profile warning: {boot['profileError']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
