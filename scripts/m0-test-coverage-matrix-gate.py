#!/usr/bin/env python3
"""M0 coverage-matrix gate — validates test plan/case templates and artifacts.

WO-TEST-TEMPLATE-DEV-01 · G-2 · Q-TST-COV-OR/FT/SR/AR · Q-TST-REV-INDEP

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
REG_ID_RE = re.compile(r"^(OR|FT|SR|AR)-\S+", re.I)
EMPTY_VALS = frozenset({"", "___", "—", "-", "|"})


def _rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(VC))
    except ValueError:
        return str(path)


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


def _is_empty(val: str) -> bool:
    v = (val or "").strip()
    return not v or v in EMPTY_VALS


def _parse_matrix_rows_by_id(text: str) -> dict[str, dict]:
    """Extract rows keyed by registered ID (OR-xxx, FT-xxx, …), not layer letter."""
    rows: dict[str, dict] = {}
    in_matrix = False
    id_col = 1
    dim_cols: dict[str, int] = {}

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            if in_matrix:
                in_matrix = False
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if not cells:
            continue
        if re.match(r"^[-:\s|]+$", stripped):
            continue
        header_blob = "|".join(cells)
        if "登记" in header_blob and "ID" in header_blob:
            in_matrix = True
            id_col = next((i for i, c in enumerate(cells) if "登记" in c and "ID" in c), 1)
            dim_cols = {}
            for i, col in enumerate(cells):
                for dim in DIMENSIONS:
                    if dim in col:
                        dim_cols[dim] = i
            if not dim_cols and len(cells) >= 5:
                dim_cols = {"正常": 2, "异常": 3, "DFX": 4}
            continue
        if not in_matrix:
            continue
        reg_id = cells[id_col] if id_col < len(cells) else ""
        if not REG_ID_RE.match(reg_id):
            continue
        dim_map: dict[str, str] = {}
        for dim, idx in dim_cols.items():
            dim_map[dim] = cells[idx] if idx < len(cells) else ""
        if not dim_map and len(cells) >= 5:
            dim_map = {"正常": cells[2], "异常": cells[3], "DFX": cells[4]}
        layer = reg_id.split("-", 1)[0].upper()
        rows[reg_id] = {"layer": layer, "dims": dim_map}
    return rows


def _check_layer_coverage(text: str, layer: str) -> list[str]:
    """G-2: enumerate each registered ID for the layer; forbid single layer-letter row."""
    failures: list[str] = []
    rows = _parse_matrix_rows_by_id(text)
    layer_rows = {rid: data for rid, data in rows.items() if data["layer"] == layer.upper()}
    if not layer_rows:
        failures.append(f"artifact: no registered IDs for layer {layer} (need e.g. {layer}-___)")
        return failures
    for reg_id, data in sorted(layer_rows.items()):
        for dim in DIMENSIONS:
            val = (data["dims"].get(dim) or "").strip()
            if _is_empty(val):
                failures.append(f"artifact: {reg_id} dimension {dim!r} is empty")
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
    reviewer_m = re.search(r"评审人\s*\|\s*([^\n|]+)", text)
    if not reviewer_m:
        reviewer_m = re.search(r"评审(?:人|确认)\s*\|\s*([^\n|]+)", text)
    if author_m and reviewer_m:
        author = author_m.group(1).strip()
        reviewer = reviewer_m.group(1).strip()
        if author and reviewer and author == reviewer and "___" not in author:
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
        tpl_fail = _check_template_keywords(text, _rel(tpl))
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
            art_fail = _check_template_keywords(text, _rel(art))
            checks.append({"id": "artifact_keywords", "ok": not art_fail, "failures": art_fail})
            failures.extend(art_fail)
            if layer:
                layer_fail = _check_layer_coverage(text, layer.upper())
                reg_ids = [
                    rid
                    for rid, data in _parse_matrix_rows_by_id(text).items()
                    if data["layer"] == layer.upper()
                ]
                checks.append(
                    {
                        "id": f"layer_{layer.upper()}",
                        "ok": not layer_fail,
                        "registeredIds": reg_ids,
                        "failures": layer_fail,
                    }
                )
                failures.extend(layer_fail)
            if check_rev_indep:
                rev_indep_ok, rev_fail = _check_rev_indep(text)
                checks.append({"id": "rev_indep", "ok": rev_indep_ok, "failures": rev_fail})
                failures.extend(rev_fail)

    return {
        "ok": not failures,
        "revIndepOk": rev_indep_ok,
        "gate": "m0-test-coverage-matrix-gate",
        "templates": [_rel(TEMPLATE_CASE), _rel(TEMPLATE_PLAN)],
        "artifact": str(artifact) if artifact else None,
        "layer": layer,
        "checks": checks,
        "failures": failures,
        "evidence": "scripts/m0-test-coverage-matrix-gate.py",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="M0 coverage-matrix gate (per registered ID · G-2)")
    ap.add_argument("--gate", action="store_true", help="exit 1 when ok=false")
    ap.add_argument("--artifact", type=Path, default=None, help="test plan/case deliverable to validate")
    ap.add_argument("--layer", choices=list(LAYERS), help="require non-empty matrix row per registered ID")
    ap.add_argument(
        "--check-rev-indep",
        action="store_true",
        help="require reviewer!=author / 禁止自评 in artifact",
    )
    args = ap.parse_args(argv)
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
