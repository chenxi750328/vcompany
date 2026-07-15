#!/usr/bin/env python3
"""M0 coverage-matrix gate — validates test plan/case templates and artifacts.

WO-TEST-COV-MATRIX-RULES-01 · Q-TST-COV-OR/FT/SR/AR · Q-TST-REV-INDEP

用法:
  python3 scripts/m0-test-coverage-matrix-gate.py --help
  python3 scripts/m0-test-coverage-matrix-gate.py --gate
  python3 scripts/m0-test-coverage-matrix-gate.py --gate --artifact docs/templates/交付件_测试用例.md
  python3 scripts/m0-test-coverage-matrix-gate.py --gate --layer OR --artifact <path>
  python3 scripts/m0-test-coverage-matrix-gate.py --gate --check-rev-indep --artifact <path>
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VC = Path(__file__).resolve().parent.parent

TEMPLATE_CASE = VC / "docs/templates/交付件_测试用例.md"
TEMPLATE_PLAN = VC / "docs/templates/交付件_测试方案.md"

DIMENSIONS = ("正常", "异常", "DFX")
LAYERS = ("OR", "FT", "SR", "AR")


def _has_matrix_section(text: str) -> bool:
    if "覆盖矩阵" in text:
        return True
    if "层×维度" in text or "层x维度" in text.lower():
        return True
    return "层" in text and "维度" in text


def _check_template_keywords(text: str, label: str) -> list[str]:
    failures: list[str] = []
    for kw in DIMENSIONS:
        if kw not in text:
            failures.append(f"{label}: missing keyword {kw!r}")
    if not _has_matrix_section(text):
        failures.append(f"{label}: missing coverage matrix section (覆盖矩阵 or 层×维度)")
    return failures


def _parse_matrix_rows(text: str) -> dict[str, dict[str, str]]:
    """Extract layer rows from markdown tables containing OR/FT/SR/AR in first column."""
    rows: dict[str, dict[str, str]] = {}
    in_table = False
    header_cols: list[str] = []

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            in_table = False
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if not cells:
            continue
        if re.match(r"^[-:\s|]+$", stripped):
            in_table = True
            continue
        if not in_table and not header_cols:
            header_cols = cells
            continue
        if not in_table:
            continue
        layer_cell = cells[0].upper()
        layer = None
        for lv in LAYERS:
            if layer_cell == lv or layer_cell.startswith(lv):
                layer = lv
                break
        if not layer:
            continue
        dim_map: dict[str, str] = {}
        for idx, col in enumerate(header_cols):
            if idx >= len(cells):
                dim_map[col] = ""
                continue
            val = cells[idx]
            for dim in DIMENSIONS:
                if dim in col:
                    dim_map[dim] = val
        if not dim_map and len(cells) >= 4:
            dim_map = {"正常": cells[2], "异常": cells[3], "DFX": cells[4] if len(cells) > 4 else ""}
        rows[layer] = dim_map
    return rows


def _check_layer_coverage(text: str, layer: str) -> list[str]:
    failures: list[str] = []
    rows = _parse_matrix_rows(text)
    row = rows.get(layer)
    if not row:
        failures.append(f"artifact: no matrix row for layer {layer}")
        return failures
    for dim in DIMENSIONS:
        val = (row.get(dim) or "").strip()
        if not val or val in ("|", "___", "—", "-"):
            failures.append(f"artifact: layer {layer} dimension {dim!r} is empty")
    return failures


def _check_rev_indep(text: str) -> tuple[bool, list[str]]:
    failures: list[str] = []
    lower = text.lower()
    has_ban = ("禁止" in text and "自评" in text) or (
        "reviewer" in lower and "author" in lower and ("!=" in text or "≠" in text or "不得" in text)
    )
    if not has_ban:
        failures.append("artifact: missing reviewer!=author / 禁止自评 declaration")
    author_m = re.search(r"作者\s*\|\s*([^\n|]+)", text)
    reviewer_m = re.search(r"评审(?:人|确认)\s*\|\s*([^\n|]+)", text)
    if author_m and reviewer_m:
        author = author_m.group(1).strip()
        reviewer = reviewer_m.group(1).strip()
        if author and reviewer and author == reviewer:
            failures.append(f"artifact: reviewer==author ({author!r})")
    return not failures, failures


def run_gate(
    *,
    artifact: Path | None = None,
    layer: str | None = None,
    check_rev_indep: bool = False,
) -> dict:
    checks: list[dict] = []
    failures: list[str] = []

    for tpl in (TEMPLATE_CASE, TEMPLATE_PLAN):
        if not tpl.is_file():
            failures.append(f"template missing: {tpl}")
            checks.append({"id": f"template_{tpl.name}", "ok": False})
            continue
        text = tpl.read_text(encoding="utf-8")
        tpl_fail = _check_template_keywords(text, str(tpl.relative_to(VC)))
        ok = not tpl_fail
        checks.append({"id": f"template_{tpl.name}", "ok": ok, "failures": tpl_fail})
        failures.extend(tpl_fail)

    rev_indep_ok = True
    if artifact:
        art = artifact if artifact.is_absolute() else VC / artifact
        if not art.is_file():
            failures.append(f"artifact not found: {art}")
            checks.append({"id": "artifact_exists", "ok": False})
        else:
            text = art.read_text(encoding="utf-8")
            art_fail = _check_template_keywords(text, str(art.relative_to(VC)))
            checks.append({"id": "artifact_keywords", "ok": not art_fail, "failures": art_fail})
            failures.extend(art_fail)
            if layer:
                layer_fail = _check_layer_coverage(text, layer.upper())
                checks.append({"id": f"layer_{layer.upper()}", "ok": not layer_fail, "failures": layer_fail})
                failures.extend(layer_fail)
            if check_rev_indep:
                rev_indep_ok, rev_fail = _check_rev_indep(text)
                checks.append({"id": "rev_indep", "ok": rev_indep_ok, "failures": rev_fail})
                failures.extend(rev_fail)

    return {
        "ok": not failures,
        "revIndepOk": rev_indep_ok,
        "gate": "m0-test-coverage-matrix-gate",
        "templates": [str(TEMPLATE_CASE.relative_to(VC)), str(TEMPLATE_PLAN.relative_to(VC))],
        "artifact": str(artifact) if artifact else None,
        "layer": layer,
        "checks": checks,
        "failures": failures,
        "evidence": "scripts/m0-test-coverage-matrix-gate.py",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="M0 coverage-matrix gate (templates + optional artifact)")
    ap.add_argument("--gate", action="store_true", help="exit 1 when ok=false")
    ap.add_argument("--artifact", type=Path, default=None, help="test plan/case deliverable to validate")
    ap.add_argument("--layer", choices=list(LAYERS), help="require non-empty matrix row for this layer")
    ap.add_argument(
        "--check-rev-indep",
        action="store_true",
        help="require reviewer!=author / 禁止自评 in artifact",
    )
    args = ap.parse_args()
    report = run_gate(
        artifact=args.artifact,
        layer=args.layer,
        check_rev_indep=args.check_rev_indep,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.gate and not report.get("ok"):
        return 1
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
