#!/usr/bin/env python3
"""M0-TRY-INT · 须在 integration worktree + VCOMPANY_PROFILE 下跑（禁手工 VCOMPANY_DATA_ROOT）。"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from vcompany_paths import load_deploy_profile, vcompany_root  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args()

    if os.environ.get("VCOMPANY_DATA_ROOT") or os.environ.get("VCOMPANY_ROOT"):
        print(json.dumps({"ok": False, "error": "unset VCOMPANY_DATA_ROOT and VCOMPANY_ROOT; use VCOMPANY_PROFILE only"}, ensure_ascii=False))
        return 1 if args.gate else 0

    prof_path = (os.environ.get("VCOMPANY_PROFILE") or "").strip()
    if not prof_path:
        print(json.dumps({"ok": False, "error": "VCOMPANY_PROFILE required"}, ensure_ascii=False))
        return 1 if args.gate else 0

    prof = load_deploy_profile()
    code = prof.get("codeRoot") or str(vcompany_root())
    cwd = Path(code).expanduser().resolve()
    if not cwd.is_dir():
        print(json.dumps({"ok": False, "error": f"codeRoot not found: {cwd}"}, ensure_ascii=False))
        return 1 if args.gate else 0

    cmds = [
        [sys.executable, "scripts/president-single-chat-gate.py", "--gate", "--http"],
        [sys.executable, "scripts/quad-sync-room-gate.py", "--gate", "--member", "ag-chenfangsi"],
    ]
    results = []
    for cmd in cmds:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=300)
        results.append({"cmd": " ".join(cmd), "exitCode": p.returncode, "stdout": (p.stdout or "")[:2000]})
        if p.returncode != 0:
            print(json.dumps({"ok": False, "cwd": str(cwd), "profile": prof_path, "results": results}, ensure_ascii=False, indent=2))
            return 1 if args.gate else 0

    print(json.dumps({"ok": True, "cwd": str(cwd), "profile": prof_path, "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
