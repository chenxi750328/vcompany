"""release-plan-active 指针 · WO-INFRA-RELEASE-PLAN-ACTIVE-POINTER-01 PTR-TDD."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))

import wo_release_plan_lib as lib  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_pointer_cache():
    lib.clear_active_pointer_cache()
    yield
    lib.clear_active_pointer_cache()


def _write_pointer(tmp_path: Path, plan_rel: str, *, plan_exists: bool = True) -> Path:
    plan_file = tmp_path / plan_rel
    if plan_exists:
        plan_file.parent.mkdir(parents=True, exist_ok=True)
        plan_file.write_text(
            json.dumps(
                {
                    "builds": [
                        {
                            "id": "V1R100C10B06",
                            "versionString": "V1R100C10B06",
                            "buildCode": "B06",
                            "deliveryClass": "infra-cross-cut",
                            "slices": [],
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
    ptr = {
        "schemaVersion": "release-plan-active-pointer-v1",
        "activeMilestone": "C10",
        "allowedMilestoneValues": ["C10", "pre-C10"],
        "planPath": plan_rel,
        "planDoc": "docs/example-plan.md",
        "buildPattern": "^V1R100C10(B\\d{2}|)$",
    }
    ptr_path = tmp_path / "release-plan-active-v1.json"
    ptr_path.write_text(json.dumps(ptr), encoding="utf-8")
    return ptr_path


def _sample_wo() -> dict:
    return {
        "id": "WO-PTR-TEST",
        "releasePlan": {
            "planRef": "data/ops/vc-v1-c10-release-plan-v1.json",
            "deliveryMilestone": "C10",
            "targetBuild": "V1R100C10B06",
            "deliveryClass": "infra-cross-cut",
        },
    }


class TestNoPointerSkip:
    def test_missing_pointer_returns_empty_issues(self, monkeypatch, tmp_path):
        monkeypatch.setattr(lib, "VC", tmp_path)
        monkeypatch.setattr(
            lib,
            "ACTIVE_POINTER_PATH",
            tmp_path / "data/ops/release-plan-active-v1.json",
        )
        issues = lib.lint_release_plan(_sample_wo())
        assert issues == []

    def test_missing_pointer_no_file_not_found_error(self, monkeypatch, tmp_path):
        monkeypatch.setattr(lib, "VC", tmp_path)
        monkeypatch.setattr(
            lib,
            "ACTIVE_POINTER_PATH",
            tmp_path / "data/ops/release-plan-active-v1.json",
        )
        try:
            lib.lint_release_plan(_sample_wo())
        except FileNotFoundError as exc:
            pytest.fail(f"must not raise FileNotFoundError: {exc}")


class TestPointerPlanMissing:
    def test_pointer_present_plan_missing_clear_issue(self, monkeypatch, tmp_path):
        plan_rel = "data/ops/missing-plan.json"
        ptr_path = _write_pointer(tmp_path, plan_rel, plan_exists=False)
        monkeypatch.setattr(lib, "VC", tmp_path)
        monkeypatch.setattr(lib, "ACTIVE_POINTER_PATH", ptr_path)
        issues = lib.lint_release_plan(_sample_wo())
        assert len(issues) == 1
        assert "active plan file missing" in issues[0]
        assert plan_rel in issues[0]
        assert "release-plan-active-v1.json" in issues[0]


class TestActivePointerBehavior:
    def test_valid_pointer_lints_wo(self, monkeypatch, tmp_path):
        plan_rel = "data/ops/vc-v1-c10-release-plan-v1.json"
        ptr_path = _write_pointer(tmp_path, plan_rel, plan_exists=True)
        monkeypatch.setattr(lib, "VC", tmp_path)
        monkeypatch.setattr(lib, "ACTIVE_POINTER_PATH", ptr_path)
        wo = {
            "id": "WO-PTR-TEST",
            "releasePlan": {
                "planRef": plan_rel,
                "deliveryMilestone": "C10",
                "targetBuild": "V1R100C10B06",
                "deliveryClass": "infra-cross-cut",
            },
        }
        issues = lib.lint_release_plan(wo)
        assert issues == []

    def test_invalid_milestone_from_pointer_config(self, monkeypatch, tmp_path):
        plan_rel = "data/ops/vc-v1-c10-release-plan-v1.json"
        ptr_path = _write_pointer(tmp_path, plan_rel, plan_exists=True)
        monkeypatch.setattr(lib, "VC", tmp_path)
        monkeypatch.setattr(lib, "ACTIVE_POINTER_PATH", ptr_path)
        wo = _sample_wo()
        wo["releasePlan"]["deliveryMilestone"] = "C11"
        issues = lib.lint_release_plan(wo)
        assert any("deliveryMilestone must be" in i for i in issues)

    def test_load_release_plan_via_pointer(self, monkeypatch, tmp_path):
        plan_rel = "data/ops/vc-v1-c10-release-plan-v1.json"
        ptr_path = _write_pointer(tmp_path, plan_rel, plan_exists=True)
        monkeypatch.setattr(lib, "VC", tmp_path)
        monkeypatch.setattr(lib, "ACTIVE_POINTER_PATH", ptr_path)
        plan = lib.load_release_plan()
        assert plan.get("builds")
