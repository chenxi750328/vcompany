from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))


def _load_case_gate():
    spec = importlib.util.spec_from_file_location(
        "m0_test_case_gate",
        VC / "scripts" / "m0-test-case-gate.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


GOOD_CASE = """\
# cases
OR-Ref AR-Ref OR FT SR AR
dimension 正常 异常 DFX
DFX 子类 性能 安全 可恢复 可观测
显示值 真源 操作
禁止 纯存在性 test -f

## 覆盖矩阵
| 层级 | 登记 ID | 正常 | 异常 | DFX |
| OR | OR-VC-001 | TC-N | TC-E | TC-D |
| FT | FT-001 | TC-N | TC-E | TC-D |
| SR | SR-001 | TC-N | TC-E | TC-D |
| AR | AR-001 | TC-N | TC-E | TC-D |

禁止 reviewer author 自评
"""

BAD_CASE_NO_DIMENSION = """\
OR-Ref AR-Ref OR FT SR AR
显示值 真源 操作 纯存在性
| 层级 | 登记 ID | 正常 | 异常 | DFX |
| OR | OR-VC-001 | | | |
"""


class TestCaseGateDimension:
    def test_negative_missing_dimension(self):
        mod = _load_case_gate()
        failures = mod._check_dimension(BAD_CASE_NO_DIMENSION, "bad")
        assert any("dimension" in f for f in failures)

    def test_negative_missing_trace_refs(self):
        mod = _load_case_gate()
        failures = mod._check_trace_refs("no refs here", "bad")
        assert any("OR-Ref" in f for f in failures)
        assert any("AR-Ref" in f for f in failures)

    def test_negative_missing_assertion_depth(self):
        mod = _load_case_gate()
        failures = mod._check_assertion_depth("OR-Ref only", "bad")
        assert any("显示值" in f for f in failures)

    def test_positive_checks_on_good_fixture(self):
        mod = _load_case_gate()
        assert mod._check_trace_refs(GOOD_CASE, "good") == []
        assert mod._check_dimension(GOOD_CASE, "good") == []
        assert mod._check_assertion_depth(GOOD_CASE, "good") == []
        assert mod._check_coverage_matrix(GOOD_CASE, "good") == []
        assert mod._check_rev_indep(GOOD_CASE, "good") == []

    def test_positive_artifact_check_ok(self, tmp_path: Path, monkeypatch):
        mod = _load_case_gate()
        monkeypatch.setattr(mod, "TEMPLATE_CASE", tmp_path / "missing-template.md")
        art = tmp_path / "cases.md"
        art.write_text(GOOD_CASE, encoding="utf-8")
        report = mod.run_gate(artifact=art)
        art_check = next(c for c in report["checks"] if c["id"] == "artifact")
        assert art_check["ok"] is True
        assert art_check["failures"] == []


class TestCaseGateCli:
    def test_main_gate_flag_executable(self):
        mod = _load_case_gate()
        rc = mod.main(["--gate"])
        assert rc in (0, 1)

    def test_help_exits_zero(self):
        mod = _load_case_gate()
        try:
            mod.main(["--help"])
        except SystemExit as e:
            assert e.code == 0
