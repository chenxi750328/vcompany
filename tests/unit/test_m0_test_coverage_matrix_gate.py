from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))


def _load_cov_gate():
    spec = importlib.util.spec_from_file_location(
        "m0_test_coverage_matrix_gate",
        VC / "scripts" / "m0-test-coverage-matrix-gate.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


GOOD_MATRIX = """\
覆盖矩阵 层×维度 正常 异常 DFX
| 层级 | 登记 ID | 正常 | 异常 | DFX |
| OR | OR-VC-001 | TC-N | TC-E | TC-D |
| OR | OR-VC-002 | TC-N | TC-E | TC-D |
| FT | FT-001 | TC-N | TC-E | TC-D |
| SR | SR-001 | TC-N | TC-E | TC-D |
| AR | AR-001 | TC-N | TC-E | TC-D |
"""

BAD_MATRIX_LAYER_LETTER_ONLY = """\
覆盖矩阵 正常 异常 DFX
| 层级 | 登记 ID | 正常 | 异常 | DFX |
| OR | OR | TC-N | TC-E | TC-D |
"""

BAD_MATRIX_EMPTY_DIM = """\
覆盖矩阵 正常 异常 DFX
| 层级 | 登记 ID | 正常 | 异常 | DFX |
| OR | OR-VC-001 | TC-N | | TC-D |
"""


class TestCoverageMatrixParse:
    def test_parse_matrix_rows_by_registered_id(self):
        mod = _load_cov_gate()
        rows = mod._parse_matrix_rows_by_id(GOOD_MATRIX)
        assert "OR-VC-001" in rows
        assert "OR-VC-002" in rows
        assert rows["OR-VC-001"]["layer"] == "OR"
        assert rows["OR-VC-001"]["dims"]["正常"] == "TC-N"

    def test_forbid_layer_letter_as_registered_id(self):
        mod = _load_cov_gate()
        rows = mod._parse_matrix_rows_by_id(BAD_MATRIX_LAYER_LETTER_ONLY)
        assert "OR" not in rows


class TestCoverageMatrixLayerCheck:
    def test_positive_layer_or_enumerates_each_id(self):
        mod = _load_cov_gate()
        failures = mod._check_layer_coverage(GOOD_MATRIX, "OR")
        assert failures == []

    def test_negative_no_registered_ids_for_layer(self):
        mod = _load_cov_gate()
        failures = mod._check_layer_coverage(BAD_MATRIX_LAYER_LETTER_ONLY, "OR")
        assert any("no registered IDs" in f for f in failures)

    def test_negative_empty_dimension_cell(self):
        mod = _load_cov_gate()
        failures = mod._check_layer_coverage(BAD_MATRIX_EMPTY_DIM, "OR")
        assert any("dimension '异常'" in f for f in failures)

    def test_run_gate_artifact_layer_or(self, tmp_path: Path, monkeypatch):
        mod = _load_cov_gate()
        # Skip outdated repo templates in DEV unit tests
        monkeypatch.setattr(mod, "TEMPLATE_CASE", tmp_path / "missing-case.md")
        monkeypatch.setattr(mod, "TEMPLATE_PLAN", tmp_path / "missing-plan.md")
        art = tmp_path / "matrix.md"
        art.write_text(GOOD_MATRIX, encoding="utf-8")
        report = mod.run_gate(artifact=art, layer="OR")
        layer_check = next(c for c in report["checks"] if c["id"] == "layer_OR")
        assert layer_check["ok"] is True
        assert "OR-VC-001" in layer_check["registeredIds"]
        assert "OR-VC-002" in layer_check["registeredIds"]


class TestCoverageMatrixCli:
    def test_main_gate_flag_executable(self):
        mod = _load_cov_gate()
        rc = mod.main(["--gate"])
        assert rc in (0, 1)

    def test_help_exits_zero(self):
        mod = _load_cov_gate()
        try:
            mod.main(["--help"])
        except SystemExit as e:
            assert e.code == 0
