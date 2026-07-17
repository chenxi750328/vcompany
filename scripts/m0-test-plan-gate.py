#!/usr/bin/env python3
"""M0 test-plan gate — validates test plan template and deliverables (T-1/T-4).

WO-TEST-TEMPLATE-DEV-01 · Q-TST-001 · G-1

用法:
  python3 scripts/m0-test-plan-gate.py --help
  python3 scripts/m0-test-plan-gate.py --gate
  python3 scripts/m0-test-plan-gate.py --gate --artifact docs/03-ipd/m0-design/SYS-测试方案_V1.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VC = Path(__file__).resolve().parent.parent
TEMPLATE_PLAN = VC / "docs/templates/交付件_测试方案.md"
DIMENSIONS = ("正常", "异常", "DFX")
LAYERS = ("OR", "FT", "SR", "AR")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(VC))
    except ValueError:
        return str(path)


def _check_build_scope_inventory(text: str, label: str) -> list[str]:
    failures: list[str] = []
    if "buildScopeInventory" not in text:
        failures.append(f"{label}: missing buildScopeInventory (T-1)")
    if "登记 ID" not in text and "登记对象" not in text:
        failures.append(f"{label}: missing 登记 ID inventory table")
    if "CCB" not in text and "总裁豁免" not in text and "豁免" not in text:
        failures.append(f"{label}: missing subset waiver discipline (CCB/总裁豁免)")
    return failures


def _check_layer_strategy(text: str, label: str) -> list[str]:
    failures: list[str] = []
    for layer in LAYERS:
        if layer not in text:
            failures.append(f"{label}: missing layer {layer} in strategy")
    has_uat = "UAT" in text or "用户验收" in text
    if not has_uat:
        failures.append(f"{label}: missing UAT/用户验收 declaration")
    return failures


def _check_uat_regression_sep(text: str, label: str) -> list[str]:
    failures: list[str] = []
    if "回归" not in text:
        failures.append(f"{label}: missing 回归 section (T-4)")
    if "UAT" not in text and "用户验收" not in text:
        failures.append(f"{label}: missing UAT section (T-4)")
    if "物理分离" not in text and "分离" not in text:
        failures.append(f"{label}: missing UAT/回归 separation declaration (T-4)")
    return failures


def _check_rev_indep(text: str, label: str) -> list[str]:
    failures: list[str] = []
    lower = text.lower()
    has_ban = ("禁止" in text and ("自评" in text or "reviewer" in lower)) or (
        "reviewer" in lower and "author" in lower and ("!=" in text or "≠" in text)
    )
    if not has_ban:
        failures.append(f"{label}: missing reviewer!=author / 禁止自评")
    return failures


def _check_coverage_matrix(text: str, label: str) -> list[str]:
    failures: list[str] = []
    for dim in DIMENSIONS:
        if dim not in text:
            failures.append(f"{label}: missing dimension keyword {dim!r}")
    if "覆盖矩阵" not in text and "层×维度" not in text:
        failures.append(f"{label}: missing coverage matrix section")
    id_re = re.compile(r"^(OR|FT|SR|AR)-\S+", re.I)
    in_matrix = False
    for line in text.splitlines():
        if "登记 ID" in line and "正常" in line:
            in_matrix = True
            continue
        if not in_matrix or not line.strip().startswith("|"):
            if in_matrix and line.strip() and not line.strip().startswith("|"):
                in_matrix = False
            continue
        if re.match(r"^[-:\s|]+$", line.strip()):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 5:
            continue
        reg_id = cells[1] if len(cells) > 1 else ""
        if not id_re.match(reg_id):
            continue
        for idx, dim in enumerate(("正常", "异常", "DFX"), start=2):
            val = cells[idx] if idx < len(cells) else ""
            if not val or val in ("___", "—", "-", "|"):
                failures.append(f"{label}: {reg_id} missing {dim} strategy")
    return failures


def run_gate(*, artifact: Path | None = None) -> dict:
    checks: list[dict] = []
    failures: list[str] = []

    targets: list[tuple[Path, str]] = []
    if TEMPLATE_PLAN.is_file():
        targets.append((TEMPLATE_PLAN, "template_plan"))
    else:
        failures.append(f"template missing: {TEMPLATE_PLAN}")
        checks.append({"id": "template_plan", "ok": False})

    if artifact:
        art = artifact if artifact.is_absolute() else VC / artifact
        if art.is_file():
            targets.append((art, "artifact"))
        else:
            failures.append(f"artifact not found: {art}")
            checks.append({"id": "artifact_exists", "ok": False})

    for path, tag in targets:
        text = _read(path)
        rel = _rel(path)
        fns: list[str] = []
        fns.extend(_check_build_scope_inventory(text, rel))
        fns.extend(_check_layer_strategy(text, rel))
        fns.extend(_check_uat_regression_sep(text, rel))
        fns.extend(_check_rev_indep(text, rel))
        fns.extend(_check_coverage_matrix(text, rel))
        checks.append({"id": tag, "path": rel, "ok": not fns, "failures": fns})
        failures.extend(fns)

    return {
        "ok": not failures,
        "gate": "m0-test-plan-gate",
        "template": _rel(TEMPLATE_PLAN),
        "artifact": str(artifact) if artifact else None,
        "checks": checks,
        "failures": failures,
        "evidence": "scripts/m0-test-plan-gate.py",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="M0 test-plan gate (T-1/T-4 + Q-TST-001)")
    ap.add_argument("--gate", action="store_true", help="exit 1 when ok=false")
    ap.add_argument("--artifact", type=Path, default=None, help="plan deliverable to validate")
    args = ap.parse_args(argv)
    report = run_gate(artifact=args.artifact)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.gate and not report.get("ok"):
        return 1
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
