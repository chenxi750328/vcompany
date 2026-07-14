#!/usr/bin/env python3
"""Post · V2S-SERVICE — vp-dashboard 绑定 integration runtime checkout。

用法:
  python3 scripts/wo-git-service-bind-gate.py --role integration --gate
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

_LIB = Path(__file__).resolve().parent / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

from wo_git_gate_lib import emit_report, gate_report, repo_root  # noqa: E402

ROLE_PATHS = {
    "integration": Path("/home/cx/.cursor/worktrees/integration-m0-runtime"),
}


def _systemd_active(unit: str = "vp-dashboard.service") -> tuple[bool, str]:
    p = subprocess.run(
        ["systemctl", "--user", "is-active", unit],
        capture_output=True,
        text=True,
        check=False,
    )
    state = (p.stdout or p.stderr or "").strip()
    return p.returncode == 0 and state == "active", state


def _systemd_exec_start(unit: str = "vp-dashboard.service") -> str:
    p = subprocess.run(
        ["systemctl", "--user", "show", unit, "-p", "ExecStart", "--value"],
        capture_output=True,
        text=True,
        check=False,
    )
    return (p.stdout or "").strip()


def run_gate(role: str) -> dict:
    checks: list[dict] = []
    failures: list[str] = []

    expected = ROLE_PATHS.get(role)
    if expected is None:
        failures.append(f"unknown role: {role!r}")
        return gate_report(False, checks, failures)

    exists = expected.is_dir()
    checks.append({"id": "checkout-dir", "ok": exists, "path": str(expected), "role": role})
    if not exists:
        failures.append(f"V2S-SERVICE: checkout missing: {expected}")
        return gate_report(False, checks, failures)

    try:
        bound = repo_root(expected)
        ok = bound.resolve() == expected.resolve()
        checks.append({"id": "checkout-git-root", "ok": ok, "root": str(bound)})
        if not ok:
            failures.append(f"V2S-SERVICE: {expected} is not a git root")
    except RuntimeError as e:
        checks.append({"id": "checkout-git-root", "ok": False})
        failures.append(str(e))

    active, state = _systemd_active()
    checks.append({"id": "vp-dashboard-active", "ok": active, "state": state})
    if not active:
        failures.append(f"V2S-SERVICE: vp-dashboard.service not active ({state!r})")

    exec_start = _systemd_exec_start()
    if exec_start:
        exec_ok = str(expected) in exec_start or "vp-dashboard-serve.py" in exec_start
        checks.append({"id": "exec-start-bind", "ok": exec_ok, "execStart": exec_start[:200]})
        if not exec_ok:
            failures.append("V2S-SERVICE: ExecStart does not reference integration checkout")

    return gate_report(not failures, checks, failures)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", default="integration", choices=sorted(ROLE_PATHS))
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args()
    report = run_gate(args.role)
    return emit_report(report, args.gate)


if __name__ == "__main__":
    raise SystemExit(main())
