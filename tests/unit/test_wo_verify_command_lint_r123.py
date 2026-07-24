"""R1/R2/R3 行为验收 · WO-INFRA-WO-LINT-SCOPE-R1R2R3-01 LINT-R-TDD."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

VC = Path(__file__).resolve().parents[2]
FIXTURES = VC / "tests/fixtures/wo-lint-r123"
sys.path.insert(0, str(VC / "scripts"))


def _load_lint():
    spec = importlib.util.spec_from_file_location(
        "wo_verify_command_lint",
        VC / "scripts" / "wo-verify-command-lint.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(name="lint_mod")
def fixture_lint_mod():
    return _load_lint()


class TestR1Syntax:
    def test_syntax_error_detected(self, lint_mod):
        path = FIXTURES / "r1_syntax_error.json"
        errors, warnings = lint_mod.lint_wo(path)
        assert warnings == []
        assert any("SyntaxError" in e and "(R1)" in e for e in errors)

    def test_valid_python_c_passes(self, lint_mod):
        wo = {
            "id": "OK",
            "verification": [
                {
                    "id": "GOOD",
                    "command": "python3 -c \"import sys; assert sys.version_info\"",
                }
            ],
        }
        path = FIXTURES / "_tmp_r1_ok.json"
        path.write_text(json.dumps(wo), encoding="utf-8")
        try:
            errors, _ = lint_mod.lint_wo(path)
            assert not any("SyntaxError" in e for e in errors)
        finally:
            path.unlink(missing_ok=True)

    def test_nested_quotes_newline_legal_python_c_no_false_syntax_error(self, lint_mod):
        """F-011 负样本：含嵌套引号+\\n 的合法 TDEV-V1 命令不得被 R1 误报 SyntaxError。"""
        tdev_wo = VC / "data/work-orders/WO-TEST-TEMPLATE-DEV-01.json"
        cmd = json.loads(tdev_wo.read_text(encoding="utf-8"))["verification"][0]["command"]
        issues = lint_mod._lint_python_c_syntax("TDEV-V1", cmd)
        assert issues == []
        path = FIXTURES / "_tmp_r1_tdev_v1.json"
        path.write_text(
            json.dumps(
                {
                    "id": "WO-FIXTURE-R1-TDEV-V1",
                    "verification": [{"id": "TDEV-V1", "command": cmd}],
                }
            ),
            encoding="utf-8",
        )
        try:
            errors, _ = lint_mod.lint_wo(path)
            assert not any("SyntaxError" in e for e in errors)
        finally:
            path.unlink(missing_ok=True)


class TestR2FileExist:
    def test_missing_script_fails_without_exempt(self, lint_mod):
        path = FIXTURES / "r2_missing_no_exempt.json"
        errors, _ = lint_mod.lint_wo(path)
        assert any(
            "nonexistent-future-gate-r123.py" in e and "R2" in e for e in errors
        )

    def test_self_pathscope_exempt(self, lint_mod):
        path = FIXTURES / "r2_self_pathscope_exempt.json"
        errors, _ = lint_mod.lint_wo(path)
        assert not any("future-self-produced-r123.py" in e for e in errors)

    def test_depends_on_producer_exempt(self, lint_mod, tmp_path, monkeypatch):
        wo_root = tmp_path
        wo_dir = wo_root / "data" / "work-orders"
        wo_dir.mkdir(parents=True)
        producer = json.loads((FIXTURES / "r2_producer_wo.json").read_text())
        (wo_dir / "WO-FIXTURE-PRODUCER.json").write_text(
            json.dumps(producer), encoding="utf-8"
        )
        monkeypatch.setattr(lint_mod, "VC", wo_root)
        consumer = FIXTURES / "r2_depends_on_exempt.json"
        errors, _ = lint_mod.lint_wo(consumer)
        assert not any("vc-traceability-gate.py" in e and "missing" in e for e in errors)

    def test_wo_declared_paths_from_producer(self, lint_mod):
        producer = json.loads((FIXTURES / "r2_producer_wo.json").read_text())
        paths = lint_mod._wo_declared_script_paths(producer)
        assert "scripts/vc-traceability-gate.py" in paths


class TestR3PathScope:
    def test_path_in_scope_helper(self, lint_mod):
        scopes = ["scripts/wo-verify-command-lint.py", "data/ops/wo-verify/WO-"]
        assert lint_mod._path_in_scope("scripts/wo-verify-command-lint.py", scopes)
        assert lint_mod._path_in_scope(
            "data/ops/wo-verify/WO-INFRA-01-LINT-R-TDD.txt", scopes
        )
        assert not lint_mod._path_in_scope("dashboard/president-console.html", scopes)

    def test_r3_default_warning_not_error(self, lint_mod, monkeypatch):
        fake_r3 = ["WO-X: tip diff outside pathScope (R3): dashboard/foo.html"]
        monkeypatch.setattr(lint_mod, "_lint_tip_path_scope", lambda wo, enabled=True: fake_r3)
        path = FIXTURES / "r3_pathscope_wo.json"
        errors, warnings = lint_mod.lint_wo(path, tip_scope_gate=False)
        assert not any("(R3)" in e for e in errors)
        assert any("(R3)" in w for w in warnings)

    def test_r3_tip_scope_promotes_to_error(self, lint_mod, monkeypatch):
        fake_r3 = ["WO-X: tip diff outside pathScope (R3): dashboard/foo.html"]
        monkeypatch.setattr(lint_mod, "_lint_tip_path_scope", lambda wo, enabled=True: fake_r3)
        path = FIXTURES / "r3_pathscope_wo.json"
        errors, warnings = lint_mod.lint_wo(path, tip_scope_gate=True)
        assert any("(R3)" in e for e in errors)
        assert warnings == []

    def test_no_tip_scope_disables_r3(self, lint_mod, monkeypatch):
        called = []

        def _track(wo, enabled=True):
            called.append(enabled)
            return ["should not appear"]

        monkeypatch.setattr(lint_mod, "_lint_tip_path_scope", _track)
        path = FIXTURES / "r3_pathscope_wo.json"
        errors, warnings = lint_mod.lint_wo(path, no_tip_scope=True)
        assert called == []
        assert not any("should not appear" in x for x in errors + warnings)
