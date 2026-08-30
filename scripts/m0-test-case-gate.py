#!/usr/bin/env python3
"""M0 test-case gate — validates test case template and deliverables (T-2/T-3).

WO-TEST-TEMPLATE-DEV-01 · Q-TST-002 · G-1

用法:
  python3 scripts/m0-test-case-gate.py --help
  python3 scripts/m0-test-case-gate.py --gate
  python3 scripts/m0-test-case-gate.py --gate --artifact docs/03-ipd/m0-design/SYS-测试用例_V1.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VC = Path(__file__).resolve().parent.parent
TEMPLATE_CASE = VC / "docs/templates/交付件_测试用例.md"
DIMENSIONS = ("正常", "异常", "DFX")
DFX_SUB = ("性能", "安全", "可恢复", "可观测")
LAYERS = ("OR", "FT", "SR", "AR")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(VC))
    except ValueError:
        return str(path)


def _check_trace_refs(text: str, label: str) -> list[str]:
    failures: list[str] = []
    if "OR-Ref" not in text:
        failures.append(f"{label}: missing OR-Ref")
    if "AR-Ref" not in text:
        failures.append(f"{label}: missing AR-Ref")
    for layer in LAYERS:
        if layer not in text:
            failures.append(f"{label}: missing layer {layer}")
    return failures


def _check_dimension(text: str, label: str) -> list[str]:
    failures: list[str] = []
    if "dimension" not in text.lower():
        failures.append(f"{label}: missing dimension field (T-2)")
    for dim in DIMENSIONS:
        if dim not in text:
            failures.append(f"{label}: missing dimension value {dim!r}")
    has_dfx_sub = any(s in text for s in DFX_SUB)
    if "DFX 子类" not in text and not has_dfx_sub:
        failures.append(f"{label}: missing DFX 子类 declaration (T-2)")
    return failures


def _check_assertion_depth(text: str, label: str) -> list[str]:
    failures: list[str] = []
    if "显示值" not in text:
        failures.append(f"{label}: missing 显示值 (T-3)")
    if "真源" not in text:
        failures.append(f"{label}: missing 真源 path (T-3)")
    if "操作" not in text:
        failures.append(f"{label}: missing 操作 column (T-3)")
    if "纯存在性" not in text and "test -f" not in text:
        failures.append(f"{label}: missing ban on pure existence assertions (T-3)")
    return failures


def _check_coverage_matrix(text: str, label: str) -> list[str]:
    failures: list[str] = []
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
                failures.append(f"{label}: {reg_id} missing {dim} case mapping")
    return failures


def _check_rev_indep(text: str, label: str) -> list[str]:
    failures: list[str] = []
    lower = text.lower()
    has_ban = ("禁止" in text and ("自评" in text or "reviewer" in lower)) or (
        "reviewer" in lower and "author" in lower
    )
    if not has_ban:
        failures.append(f"{label}: missing reviewer!=author / 禁止自评")
    return failures


def run_gate(*, artifact: Path | None = None) -> dict:
    checks: list[dict] = []
    failures: list[str] = []

    targets: list[tuple[Path, str]] = []
    if TEMPLATE_CASE.is_file():
        targets.append((TEMPLATE_CASE, "template_case"))
    else:
        failures.append(f"template missing: {TEMPLATE_CASE}")
        checks.append({"id": "template_case", "ok": False})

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
        fns.extend(_check_trace_refs(text, rel))
        fns.extend(_check_dimension(text, rel))
        fns.extend(_check_assertion_depth(text, rel))
        fns.extend(_check_coverage_matrix(text, rel))
        fns.extend(_check_rev_indep(text, rel))
        checks.append({"id": tag, "path": rel, "ok": not fns, "failures": fns})
        failures.extend(fns)

    return {
        "ok": not failures,
        "gate": "m0-test-case-gate",
        "template": _rel(TEMPLATE_CASE),
        "artifact": str(artifact) if artifact else None,
        "checks": checks,
        "failures": failures,
        "evidence": "scripts/m0-test-case-gate.py",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="M0 test-case gate (T-2/T-3 + Q-TST-002)")
    ap.add_argument("--gate", action="store_true", help="exit 1 when ok=false")
    ap.add_argument("--artifact", type=Path, default=None, help="case deliverable to validate")
    args = ap.parse_args(argv)
    report = run_gate(artifact=args.artifact)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.gate and not report.get("ok"):
        return 1
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
