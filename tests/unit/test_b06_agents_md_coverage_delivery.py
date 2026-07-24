"""B06 各AG的MD 域交付 · AGENTS.md 覆盖率 gate 正/负样本（TDD）。"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

VC = Path(__file__).resolve().parents[2]
_GATE_PATH = VC / "scripts" / "ag-identity-runtime-gate.py"
_spec = importlib.util.spec_from_file_location("ag_identity_runtime_gate", _GATE_PATH)
assert _spec and _spec.loader
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)

GOOD_L1 = """# 测试 AG · L1 身份

> **L2 职权** → docs/04-ops/roles/开发.md
> **L3 本项目** → spawn 注入 data/projects/<projectId>/project-norms.json（**L1 不写 projectId**）

你是**测试员**（`ag-test-a`），**开发工程师**。工作区 `/tmp/vc` · 通道 Cursor。

---

## 1. 岗位身份

- 在 AR/设计契约内实现代码；对补丁可验证性负责。
- 零人工纪律（最高优先级）。
"""


def _write_roster(root: Path, agents: list[dict]) -> Path:
    roster_dir = root / "data"
    roster_dir.mkdir(parents=True, exist_ok=True)
    roster_path = roster_dir / "roster-test.json"
    roster_path.write_text(
        json.dumps({"schemaVersion": "test", "agents": agents}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return roster_path


def _write_agents_md(vc: Path, slug: str, body: str = GOOD_L1) -> Path:
    ag_dir = vc / "data" / slug
    ag_dir.mkdir(parents=True, exist_ok=True)
    path = ag_dir / "AGENTS.md"
    path.write_text(body, encoding="utf-8")
    return path


@pytest.fixture()
def mini_vc(tmp_path: Path) -> Path:
    vc = tmp_path / "vc"
    vc.mkdir()
    return vc


class TestAgentsMdCoverage:
    def test_run_gate_passes_full_roster(self, mini_vc: Path) -> None:
        agents = [
            {"slug": "alpha", "memberId": "ag-alpha", "dataDir": "data/alpha/"},
            {"slug": "beta", "memberId": "ag-beta", "dataDir": "data/beta/"},
        ]
        roster = _write_roster(mini_vc, agents)
        _write_agents_md(mini_vc, "alpha")
        _write_agents_md(mini_vc, "beta")
        report = gate.run_gate(vc_root=mini_vc, roster_rel=str(roster.relative_to(mini_vc)))
        assert report["ok"] is True
        assert report["coverage"]["present"] == 2
        assert report["coverage"]["missing"] == []

    def test_run_gate_fails_missing_agents_md(self, mini_vc: Path) -> None:
        agents = [{"slug": "solo", "memberId": "ag-solo", "dataDir": "data/solo/"}]
        roster = _write_roster(mini_vc, agents)
        report = gate.run_gate(vc_root=mini_vc, roster_rel=str(roster.relative_to(mini_vc)))
        assert report["ok"] is False
        assert report["coverage"]["missing"] == ["solo"]
        assert any(c["id"] == "AGENTS-MD-COVERAGE" and not c["ok"] for c in report["checks"])

    def test_run_gate_fails_l1_work_order_binding(self, mini_vc: Path) -> None:
        agents = [{"slug": "bad", "memberId": "ag-bad", "dataDir": "data/bad/"}]
        roster = _write_roster(mini_vc, agents)
        _write_agents_md(
            mini_vc,
            "bad",
            GOOD_L1 + "\n\n当前工单：WO-DEV-B06-DELIVERY-AGENTS-MD-COVERAGE-01\n",
        )
        report = gate.run_gate(vc_root=mini_vc, roster_rel=str(roster.relative_to(mini_vc)))
        assert report["ok"] is False
        assert any("L1-PURITY" == c["id"] and not c["ok"] for c in report["checks"])

    def test_run_gate_allows_prompt_wo_layer_pointer(self, mini_vc: Path) -> None:
        agents = [{"slug": "ok", "memberId": "ag-ok", "dataDir": "data/ok/"}]
        roster = _write_roster(mini_vc, agents)
        body = GOOD_L1 + "\n> **L4 本工单** → docs/templates/PROMPT_WO-DEV-开发.md\n"
        _write_agents_md(mini_vc, "ok", body)
        report = gate.run_gate(vc_root=mini_vc, roster_rel=str(roster.relative_to(mini_vc)))
        assert report["ok"] is True

    def test_waive_reduces_required_coverage(self, mini_vc: Path) -> None:
        agents = [
            {"slug": "have", "memberId": "ag-have", "dataDir": "data/have/"},
            {"slug": "skip", "memberId": "ag-skip", "dataDir": "data/skip/"},
        ]
        roster = _write_roster(mini_vc, agents)
        _write_agents_md(mini_vc, "have")
        signoff = mini_vc / "data" / "ops" / "president-signoff" / "test-signoff.json"
        signoff.parent.mkdir(parents=True, exist_ok=True)
        signoff.write_text("{}", encoding="utf-8")
        waive = mini_vc / "data" / "ops" / "ag-agents-md-waive-v1.json"
        waive.parent.mkdir(parents=True, exist_ok=True)
        waive.write_text(
            json.dumps(
                {
                    "presidentSignoffRef": "data/ops/president-signoff/test-signoff.json",
                    "waivedSlugs": ["skip"],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        report = gate.run_gate(
            vc_root=mini_vc,
            roster_rel=str(roster.relative_to(mini_vc)),
            waive_rel=str(waive.relative_to(mini_vc)),
        )
        assert report["ok"] is True
        assert report["coverage"]["waived"] == 1
        assert report["coverage"]["required"] == 1

    def test_l1_body_sha256_prefix_stable(self) -> None:
        sha1 = gate.l1_body_sha256_prefix(GOOD_L1)
        sha2 = gate.l1_body_sha256_prefix(GOOD_L1)
        assert sha1 == sha2
        assert len(sha1) == 16
        assert all(c in "0123456789abcdef" for c in sha1)


class TestGateCli:
    def test_gate_script_supports_gate_and_json_flags(self, mini_vc: Path) -> None:
        agents = [{"slug": "cli", "memberId": "ag-cli", "dataDir": "data/cli/"}]
        roster = _write_roster(mini_vc, agents)
        _write_agents_md(mini_vc, "cli")
        env = {
            "AG_IDENTITY_VC_ROOT": str(mini_vc),
            "AG_IDENTITY_ROSTER": str(roster.relative_to(mini_vc)),
        }
        proc = subprocess.run(
            [sys.executable, str(_GATE_PATH), "--gate", "--json"],
            cwd=str(VC),
            capture_output=True,
            text=True,
            env={**os.environ, **env},
            check=False,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        payload = json.loads(proc.stdout)
        assert payload.get("ok") is True
