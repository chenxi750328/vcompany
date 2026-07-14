#!/usr/bin/env python3
"""M0 integration slice · stack/scheduling alignment gate.

slice-integration 真源：data/ops/m0-branch-ft-sr-registry-v1.json
调度/栈对齐机读探针（非全量 SYS 测；缺失 pathScope 项仅记录 deferred）。

用法:
  python3 scripts/m0-stack-sched-alignment-test-gate.py --gate
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

VC = Path(__file__).resolve().parent.parent
REGISTRY = VC / "data/ops/m0-branch-ft-sr-registry-v1.json"
SLICE_GATE = VC / "scripts/m0-ft-sr-slice-gate.py"
SELF = VC / "scripts/m0-stack-sched-alignment-test-gate.py"
SCHED_LIB = VC / "scripts/scheduling_input_lib.py"

EXPECTED_TEST_CASE_IDS = {
    "SYS-02",
    "SYS-04",
    "SYS-05",
    "SYS-06",
    "SYS-09",
    "M0-TRY-DEP",
    "M0-TRY-INT",
}

M0_TRY_SCRIPT_HINTS = [
    "scripts/m0-deploy-api-gate.py",
    "scripts/m0-runtime-checkout-resolve.py",
    "scripts/m0-runtime-checkout-gate.py",
]


def _load_registry() -> dict:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def _slice_integration(reg: dict) -> dict | None:
    for sl in reg.get("slices") or []:
        if sl.get("id") == "slice-integration":
            return sl
    return None


def _import_scheduling_lib():
    spec = importlib.util.spec_from_file_location("scheduling_input_lib", SCHED_LIB)
    if spec is None or spec.loader is None:
        raise ImportError("scheduling_input_lib spec missing")
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(VC / "scripts"))
    spec.loader.exec_module(mod)
    return mod


def run_gate() -> dict:
    checks: list[dict] = []
    failures: list[str] = []

    def add(check_id: str, ok: bool, **extra) -> None:
        checks.append({"id": check_id, "ok": ok, **extra})
        if not ok:
            failures.append(check_id)

    if not REGISTRY.is_file():
        add("registry_file", False, path=str(REGISTRY))
        return {"ok": False, "sliceId": "slice-integration", "checks": checks, "failures": failures}

    reg = _load_registry()
    add("registry_file", True, path=str(REGISTRY.relative_to(VC)))

    sl = _slice_integration(reg)
    add("slice_integration_exists", sl is not None)
    if not sl:
        return {"ok": False, "sliceId": "slice-integration", "checks": checks, "failures": failures}

    gate_cmd = ((sl.get("gate") or {}).get("command") or "").strip()
    add(
        "gate_command_aligned",
        "m0-stack-sched-alignment-test-gate.py" in gate_cmd and "--gate" in gate_cmd,
        command=gate_cmd,
    )

    got_ids = set(sl.get("testCaseIds") or [])
    add(
        "test_case_ids",
        got_ids == EXPECTED_TEST_CASE_IDS,
        expected=sorted(EXPECTED_TEST_CASE_IDS),
        got=sorted(got_ids),
    )

    integration_gate = (reg.get("integrationGate") or "").strip()
    add(
        "integration_gate_references_slice_gate",
        "m0-stack-sched-alignment-test-gate.py" in integration_gate,
        command=integration_gate[:200],
    )

    add("self_script_on_disk", SELF.is_file())
    add("slice_gate_wiring", SLICE_GATE.is_file() and "m0-stack-sched-alignment-test-gate.py" in SLICE_GATE.read_text(encoding="utf-8"))

    pathscope = sl.get("pathScope") or []
    deferred: list[str] = []
    present: list[str] = []
    for rel in pathscope:
        p = VC / rel
        if p.is_file():
            present.append(rel)
        else:
            deferred.append(rel)

    core_scripts = [
        "scripts/m0-stack-sched-alignment-test-gate.py",
        "scripts/m0-ft-sr-slice-gate.py",
        "scripts/scheduling_input_lib.py",
    ]
    add(
        "core_scripts_present",
        all((VC / rel).is_file() for rel in core_scripts),
        paths=core_scripts,
    )
    add(
        "pathscope_self_present",
        "scripts/m0-stack-sched-alignment-test-gate.py" in present,
        present=present,
        deferred=deferred,
    )
    add(
        "pathscope_probe",
        True,
        present=present,
        deferred=deferred,
        note="deferred entries are TEST/deploy scope; not required for INFRA alignment gate",
    )

    try:
        sil = _import_scheduling_lib()
        add("scheduling_input_lib_import", True)
    except Exception as exc:
        add("scheduling_input_lib_import", False, error=str(exc)[:160])
        sil = None

    if sil is not None:
        health = sil.load_team_health()
        add(
            "scheduling_input_team_health",
            isinstance(health, dict) and "checks" in health,
            ok_flag=health.get("ok"),
            checkCount=len(health.get("checks") or []),
        )
        cost = sil.load_cost_context()
        add(
            "scheduling_input_cost",
            isinstance(cost, dict) and cost.get("traffic") in {"red", "yellow", "green"},
            traffic=cost.get("traffic"),
        )

    try_probes: list[dict] = []
    for rel in M0_TRY_SCRIPT_HINTS:
        p = VC / rel
        try_probes.append({"path": rel, "exists": p.is_file()})
    add("m0_try_script_probe", True, probes=try_probes)

    return {
        "ok": not failures,
        "sliceId": "slice-integration",
        "branch": sl.get("branch"),
        "checks": checks,
        "failures": failures,
        "evidence": "scripts/m0-stack-sched-alignment-test-gate.py",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="M0 stack/scheduling alignment gate (slice-integration)")
    ap.add_argument("--gate", action="store_true", help="run alignment checks; exit 1 when ok=false")
    args = ap.parse_args()

    if not args.gate:
        ap.print_help()
        return 2

    report = run_gate()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
