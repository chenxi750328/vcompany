#!/usr/bin/env python3
"""Gate: profile.codeRoot 与 checkout registry 一致（防改错目录）。"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from vcompany_paths import VC, load_deploy_profile

REGISTRY = VC / "data/ops/m0-runtime-checkout-registry-v1.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--profile", default=os.environ.get("VCOMPANY_PROFILE"))
    args = ap.parse_args()

    if not args.gate:
        ap.print_help()
        return 2

    reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
    ir = reg["integrationRuntime"]
    expected_dir = None
    for c in reg["checkouts"]:
        if c["id"] == ir["checkoutId"]:
            expected_dir = Path(c["checkoutDir"]).resolve()
            break
    if expected_dir is None:
        print(json.dumps({"ok": False, "error": "integration checkout missing in registry"}, ensure_ascii=False))
        return 1

    profile_path = args.profile or ir["profilePath"]
    prof = load_deploy_profile(profile_path) if profile_path else {}
    code_root = prof.get("codeRoot")
    if not code_root:
        print(json.dumps({"ok": False, "error": "profile codeRoot unset", "profile": profile_path}, ensure_ascii=False))
        return 1

    actual = Path(code_root).resolve()
    ok = actual == expected_dir
    legacy = None
    for c in reg["checkouts"]:
        leg = c.get("legacyCheckoutDir")
        if leg and Path(leg).resolve() == actual:
            legacy = leg
            break

    body = {
        "ok": ok,
        "expectedCheckoutDir": str(expected_dir),
        "profileCodeRoot": str(actual),
        "profilePath": profile_path,
        "legacyPathDetected": legacy,
    }
    if not ok:
        body["hint"] = f"update profile codeRoot to {expected_dir} or git worktree move"
    print(json.dumps(body, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
