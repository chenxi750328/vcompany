from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

VC = Path(__file__).resolve().parents[2]
_GATE_PATH = VC / "scripts/team-dispatch-receipt-gate.py"
_spec = importlib.util.spec_from_file_location("team_dispatch_receipt_gate", _GATE_PATH)
assert _spec and _spec.loader
_gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_gate)
check_read_side_consistency = _gate.check_read_side_consistency
find_dispatch_receipts = _gate.find_dispatch_receipts
run_gate = _gate.run_gate


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


@pytest.fixture()
def mini_vc(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    team = {
        "members": [
            {
                "memberId": "ag-chenfangsi",
                "displayName": "陈方思",
                "memberType": "ag",
                "status": "active",
            },
            {
                "memberId": "ag-chenfangzhu",
                "displayName": "陈方柱",
                "memberType": "ag",
                "status": "active",
            },
        ]
    }
    health = {
        "checks": [
            {
                "id": "bridge_backlog",
                "ok": True,
                "detail": {"chenfangsi": 0, "chenfangzhu": 0},
            }
        ]
    }
    issue_cfg = {
        "bridge_members": {
            "ag-chenfangsi": "data/chenfangsi",
            "ag-chenfangzhu": "data/chenfangzhu",
        }
    }
    _write(data / "team-members.json", team)
    _write(data / "team-channel-health.json", health)
    _write(data / "issue-dispatch-config.json", issue_cfg)
    return tmp_path


class TestReadSideConsistency:
    def test_positive_bridge_keys_align(self, mini_vc: Path) -> None:
        team = json.loads((mini_vc / "data/team-members.json").read_text(encoding="utf-8"))
        health = json.loads((mini_vc / "data/team-channel-health.json").read_text(encoding="utf-8"))
        cfg = json.loads((mini_vc / "data/issue-dispatch-config.json").read_text(encoding="utf-8"))
        ok, issues, _meta = check_read_side_consistency(team, health, cfg)
        assert ok is True
        assert issues == []

    def test_negative_missing_bridge_backlog_key(self, mini_vc: Path) -> None:
        health_path = mini_vc / "data/team-channel-health.json"
        health = json.loads(health_path.read_text(encoding="utf-8"))
        health["checks"][0]["detail"] = {"chenfangsi": 0}
        _write(health_path, health)
        team = json.loads((mini_vc / "data/team-members.json").read_text(encoding="utf-8"))
        cfg = json.loads((mini_vc / "data/issue-dispatch-config.json").read_text(encoding="utf-8"))
        ok, issues, _meta = check_read_side_consistency(team, health, cfg)
        assert ok is False
        assert any("chenfangzhu" in i for i in issues)

    def test_registry_gap_does_not_fail_when_folders_align(self, mini_vc: Path) -> None:
        cfg_path = mini_vc / "data/issue-dispatch-config.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["bridge_members"]["ag-chenfangwu"] = "data/chenfangwu"
        health_path = mini_vc / "data/team-channel-health.json"
        health = json.loads(health_path.read_text(encoding="utf-8"))
        health["checks"][0]["detail"] = {"chenfangsi": 0, "chenfangzhu": 0, "chenfangwu": 0}
        _write(cfg_path, cfg)
        _write(health_path, health)
        team = json.loads((mini_vc / "data/team-members.json").read_text(encoding="utf-8"))
        ok, issues, meta = check_read_side_consistency(team, health, cfg)
        assert ok is True
        assert issues == []
        assert meta.get("registryGaps")


class TestDispatchReceipts:
    def test_finds_real_dispatch_outbox(self, mini_vc: Path) -> None:
        outbox = mini_vc / "data/chenzhengfei/outbox/WO-DEV-SAMPLE-01.json"
        _write(
            outbox,
            {
                "woId": "WO-DEV-SAMPLE-01",
                "taskId": "WO-DEV-SAMPLE-01-dispatch",
                "memberId": "ag-chenzhengfei",
                "complianceReceipt": {"gateResult": "PASS"},
                "verify": [{"id": "DEV-TDD", "exitCode": 0}],
            },
        )
        rows = find_dispatch_receipts(mini_vc)
        assert len(rows) == 1
        assert rows[0]["woId"] == "WO-DEV-SAMPLE-01"

    def test_excludes_health_probe_receipt(self, mini_vc: Path) -> None:
        outbox = mini_vc / "data/chenzhengfei/outbox/WO-DEV-UQ-HEALTH-TRUTH-01.json"
        _write(
            outbox,
            {
                "woId": "WO-DEV-UQ-HEALTH-TRUTH-01",
                "summary": "team-channel-health probe only",
                "complianceReceipt": {"gateResult": "PASS"},
            },
        )
        rows = find_dispatch_receipts(mini_vc)
        assert rows == []

    def test_negative_no_success_receipt(self, mini_vc: Path) -> None:
        rows = find_dispatch_receipts(mini_vc)
        assert rows == []


class TestRunGate:
    def test_gate_pass_with_receipt(self, mini_vc: Path) -> None:
        _write(
            mini_vc / "data/chenzhengfei/outbox/WO-DEV-SAMPLE-01.json",
            {
                "woId": "WO-DEV-SAMPLE-01",
                "complianceReceipt": {"gateResult": "PASS"},
            },
        )
        result = run_gate(mini_vc)
        assert result["ok"] is True
        assert result["checks"]["readSideConsistency"]["ok"] is True
        assert result["checks"]["dispatchReceipt"]["count"] >= 1

    def test_gate_fail_without_receipt(self, mini_vc: Path) -> None:
        result = run_gate(mini_vc)
        assert result["ok"] is False
        assert any("no real dispatch" in i for i in result["issues"])


class TestGateCli:
    def test_cli_gate_json_exit_zero_on_real_vc(self) -> None:
        p = subprocess.run(
            [
                sys.executable,
                str(VC / "scripts/team-dispatch-receipt-gate.py"),
                "--gate",
                "--json",
            ],
            cwd=VC,
            capture_output=True,
            text=True,
            timeout=30,
        )
        blob = p.stdout + p.stderr
        assert p.returncode == 0, blob[-800:]
        payload = json.loads(blob[blob.find("{") : blob.rfind("}") + 1])
        assert payload.get("ok") is True
