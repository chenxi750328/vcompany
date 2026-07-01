#!/usr/bin/env python3
"""M0 全栈 FT/SR 切片 gate · 真源 data/ops/m0-branch-ft-sr-registry-v1.json"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

VC = Path(__file__).resolve().parent.parent
REG = VC / "data/ops/m0-branch-ft-sr-registry-v1.json"

# sliceId -> pytest paths（正交；integration 走全量 gate）
SLICE_TESTS: dict[str, list[str]] = {
    "inv-1-dispatcher": [
        "tests/unit/test_ag_dispatch.py",
        "tests/unit/test_dispatch_inbox_lib.py",
        "tests/integration/test_m0_sched_integration.py",
    ],
    "ft-dag-01-tick": [
        "tests/unit/test_wo_dag_tick_lib.py",
        "tests/integration/test_m0_wo_dag_int.py",
    ],
    "ft-dag-02-stall": ["tests/integration/test_m0_wo_dag_int.py"],
    "sr-test-dispatch": ["tests/integration/test_m0_wo_dag_int.py"],
    "ft-wo-dag-advance-001": ["tests/integration/test_m0_wo_dag_int.py"],
    "ft-exec-01-president-chat": ["tests/integration/test_m0_gov_int.py"],
    "ft-exec-03-president-ui": ["tests/integration/test_m0_gov_int.py"],
    "ft-dash-04-health": ["tests/integration/test_m0_gov_int.py"],
    "sr-meet-gate": [
        "tests/integration/test_m0_meeting_int.py",
        "tests/integration/test_meeting_arch_chain.py",
    ],
    "sr-meet-turn": [
        "tests/integration/test_m0_meeting_int.py",
        "tests/unit/test_quad_meeting_targets.py",
    ],
    "ft-dash-01-wo": ["tests/integration/test_m0_dashboard_int.py"],
    "ft-prog-01-team": ["tests/integration/test_m0_dashboard_int.py"],
    "ft-prog-02-issue": ["tests/integration/test_m0_dashboard_int.py"],
    "ft-sc-disn-01-gateway": ["tests/integration/test_m0_trigger_int.py"],
    "ft-sc-disp-01-loop": ["tests/integration/test_m0_trigger_int.py"],
    "ft-sc-disp-03-policy": ["tests/integration/test_m0_trigger_int.py"],
    "sr-runtime-loop-suppress": [
        "tests/integration/test_m0_trigger_int.py",
        "tests/unit/test_trigger_loop_suppress_lib.py",
        "tests/unit/test_dispatch_inbox_lib.py",
    ],
    "sr-vp-wo-status": ["tests/unit/test_vp_wo_run_status.py"],
}


def _load() -> dict:
    return json.loads(REG.read_text(encoding="utf-8"))


def _slice(sl_id: str) -> dict | None:
    for s in _load().get("slices", []):
        if s["id"] == sl_id:
            return s
    return None


def run_slice(slice_id: str) -> dict:
    sl = _slice(slice_id)
    if not sl:
        return {"ok": False, "error": f"unknown slice: {slice_id}"}
    if slice_id == "slice-integration":
        cmd = [sys.executable, str(VC / "scripts/m0-stack-sched-alignment-test-gate.py"), "--gate"]
        p = subprocess.run(cmd, cwd=VC, capture_output=True, text=True, check=False)
        return {
            "ok": p.returncode == 0,
            "exitCode": p.returncode,
            "sliceId": slice_id,
            "branch": sl.get("branch"),
            "command": " ".join(cmd),
            "stdout": (p.stdout or "")[-3000:],
        }
    if slice_id == "chore-dash-07":
        ok = (VC / ".gitignore").is_file()
        return {"ok": ok, "sliceId": slice_id, "branch": sl.get("branch")}
    paths = [str(VC / p) for p in SLICE_TESTS.get(slice_id, []) if (VC / p).is_file()]
    if not paths:
        return {"ok": False, "error": f"no tests for {slice_id}", "slice": sl}
    cmd = [sys.executable, "-m", "pytest", "-q", "--tb=line"] + paths
    p = subprocess.run(cmd, cwd=VC, capture_output=True, text=True, check=False)
    return {
        "ok": p.returncode == 0,
        "exitCode": p.returncode,
        "sliceId": slice_id,
        "branch": sl.get("branch"),
        "architectureElement": sl.get("architectureElement"),
        "ftSr": sl.get("ftSr"),
        "tests": len(paths),
        "command": " ".join(cmd),
        "stdout": (p.stdout or "")[-3000:],
        "stderr": (p.stderr or "")[-1000:],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slice")
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.list:
        for s in _load().get("slices", []):
            print(
                s["id"],
                s.get("branch"),
                s.get("architectureElement"),
                s.get("ftSr"),
            )
        return 0
    if not args.slice:
        ap.error("--slice required unless --list")
    out = run_slice(args.slice)
    if args.gate:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(out.get("stdout") or json.dumps(out))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
