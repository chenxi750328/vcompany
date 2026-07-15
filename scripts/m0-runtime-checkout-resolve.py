#!/usr/bin/env python3
"""Resolve M0 runtime checkout binding for AG dispatch.

用法:
  python3 scripts/m0-runtime-checkout-resolve.py --role integration
  python3 scripts/m0-runtime-checkout-resolve.py --role integration --json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

VC = Path(__file__).resolve().parent.parent
REGISTRY = VC / "data/ops/m0-runtime-checkout-registry-v1.json"

# L1 正式枝名；checkout 目录迁移期 alias 见 integration-m0-runtime
INTEGRATION_GIT_BRANCH = "integration/vcompany-v1"
INTEGRATION_SLICE_ID = "slice-integration"

CHECKOUT_CANDIDATES = (
    Path("/home/cx/.cursor/worktrees/integration-vcompany-v1"),
    Path("/home/cx/.cursor/worktrees/integration-m0-runtime"),
)


def _git_branch(checkout_dir: Path) -> str | None:
    if not checkout_dir.is_dir():
        return None
    try:
        out = subprocess.check_output(
            ["git", "-C", str(checkout_dir), "branch", "--show-current"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        return out or None
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def _resolve_checkout_dir() -> Path:
    if REGISTRY.is_file():
        try:
            reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
            ir = reg.get("integrationRuntime") or {}
            checkout_id = ir.get("checkoutId")
            for c in reg.get("checkouts") or []:
                if c.get("id") == checkout_id and c.get("checkoutDir"):
                    p = Path(c["checkoutDir"]).expanduser()
                    if p.is_dir():
                        return p.resolve()
        except (json.JSONDecodeError, KeyError, TypeError):
            pass

    for candidate in CHECKOUT_CANDIDATES:
        if candidate.is_dir():
            return candidate.resolve()

    # 默认可推导路径（目录尚未 clone 时仍输出四字段）
    return CHECKOUT_CANDIDATES[1].resolve()


def resolve_integration() -> dict:
    checkout_dir = _resolve_checkout_dir()
    data_root = (VC / "data").resolve()
    profile_path = (data_root / "deploy" / "profile.integration-local.json").resolve()

    binding = {
        "role": "integration",
        "sliceId": INTEGRATION_SLICE_ID,
        "checkoutDir": str(checkout_dir),
        "gitBranch": INTEGRATION_GIT_BRANCH,
        "dataRoot": str(data_root),
        "profilePath": str(profile_path),
    }

    detected = _git_branch(checkout_dir)
    if detected:
        binding["detectedGitBranch"] = detected

    if REGISTRY.is_file():
        try:
            reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
            ir = reg.get("integrationRuntime") or {}
            if ir.get("profilePath"):
                binding["profilePath"] = str(Path(ir["profilePath"]).expanduser().resolve())
        except (json.JSONDecodeError, TypeError):
            pass

    return binding


def main() -> int:
    ap = argparse.ArgumentParser(description="Resolve M0 runtime checkout binding")
    ap.add_argument("--role", required=True, choices=["integration"], help="runtime role")
    ap.add_argument("--json", action="store_true", help="emit JSON on stdout")
    args = ap.parse_args()

    if args.role != "integration":
        print(f"unsupported role: {args.role}", file=sys.stderr)
        return 2

    binding = resolve_integration()
    if args.json:
        print(json.dumps(binding, ensure_ascii=False, indent=2))
    else:
        for key in ("checkoutDir", "gitBranch", "dataRoot", "profilePath", "role", "sliceId"):
            if key in binding:
                print(f"{key}={binding[key]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
