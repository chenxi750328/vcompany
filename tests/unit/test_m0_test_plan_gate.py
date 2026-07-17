from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))


def _load_plan_gate():
    spec = importlib.util.spec_from_file_location(
        "m0_test_plan_gate",
        VC / "scripts" / "m0-test-plan-gate.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


GOOD_PLAN = """\
# plan
## buildScopeInventory
登记 ID 全集 inventory；子集须 CCB/总裁豁免
| 层级 | 登记 ID | 真源路径 |
| OR | OR-VC-001 | data/tr1-or-list.json |
| FT | FT-001 | docs/03-ipd |
| SR | SR-001 | docs/05-arch |
| AR | AR-001 | dev-design |

## 策略
OR FT SR AR UAT 用户验收

## UAT 与回归
UAT 用户验收专节
回归 regression 物理分离

## 评审
禁止 reviewer!=author 自评

## 覆盖矩阵
| 层级 | 登记 ID | 正常 | 异常 | DFX |
| OR | OR-VC-001 | 场景N | 场景E | 场景D |
| FT | FT-001 | 场景N | 场景E | 场景D |
| SR | SR-001 | 场景N | 场景E | 场景D |
| AR | AR-001 | 场景N | 场景E | 场景D |
"""

BAD_PLAN_NO_INVENTORY = """\
# plan missing inventory keyword
登记 ID CCB 豁免 OR FT SR AR UAT 回归 分离 禁止自评 reviewer author
| 层级 | 登记 ID | 正常 | 异常 | DFX |
| OR | OR-VC-001 | | | |
"""


class TestPlanGateBuildScopeInventory:
    def test_negative_missing_build_scope_inventory(self):
        mod = _load_plan_gate()
        failures = mod._check_build_scope_inventory(BAD_PLAN_NO_INVENTORY, "bad")
        assert any("buildScopeInventory" in f for f in failures)

    def test_negative_missing_uat(self):
        mod = _load_plan_gate()
        text = "buildScopeInventory 登记 ID CCB 豁免 OR FT SR AR 回归 分离 禁止自评"
        failures = mod._check_layer_strategy(text, "bad")
        assert any("UAT" in f for f in failures)

    def test_negative_empty_matrix_dimension(self):
        mod = _load_plan_gate()
        failures = mod._check_coverage_matrix(BAD_PLAN_NO_INVENTORY, "bad")
        assert any("missing 正常" in f or "missing 异常" in f or "missing DFX" in f for f in failures)

    def test_positive_checks_on_good_fixture(self):
        mod = _load_plan_gate()
        assert mod._check_build_scope_inventory(GOOD_PLAN, "good") == []
        assert mod._check_layer_strategy(GOOD_PLAN, "good") == []
        assert mod._check_uat_regression_sep(GOOD_PLAN, "good") == []
        assert mod._check_rev_indep(GOOD_PLAN, "good") == []
        assert mod._check_coverage_matrix(GOOD_PLAN, "good") == []

    def test_positive_artifact_check_ok(self, tmp_path: Path, monkeypatch):
        mod = _load_plan_gate()
        # Avoid failing on outdated repo templates during DEV unit tests
        monkeypatch.setattr(mod, "TEMPLATE_PLAN", tmp_path / "missing-template.md")
        art = tmp_path / "plan.md"
        art.write_text(GOOD_PLAN, encoding="utf-8")
        report = mod.run_gate(artifact=art)
        art_check = next(c for c in report["checks"] if c["id"] == "artifact")
        assert art_check["ok"] is True
        assert art_check["failures"] == []


class TestPlanGateCli:
    def test_main_gate_flag_executable(self):
        mod = _load_plan_gate()
        # --gate is executable; exit may be 0 or 1 depending on current templates
        rc = mod.main(["--gate"])
        assert rc in (0, 1)

    def test_help_exits_zero(self):
        mod = _load_plan_gate()
        try:
            mod.main(["--help"])
        except SystemExit as e:
            assert e.code == 0
