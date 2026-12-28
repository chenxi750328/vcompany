"""B06 单聊 live delivery · president-single-chat-gate 单元测试（正/负样本）。"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))
GATE_SCRIPT = VC / "scripts" / "president-single-chat-gate.py"


def _load_gate_module():
    spec = importlib.util.spec_from_file_location("president_single_chat_gate", GATE_SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["president_single_chat_gate"] = mod
    spec.loader.exec_module(mod)
    return mod


gate = _load_gate_module()


class TestIsReadableReply:
    """journal_readable 判据 · 正/负样本。"""

    @pytest.mark.parametrize(
        "text",
        [
            "president-single-chat-gate-OK",
            "【E2E探针·20260724-173228】回复一行：通路正常",
            "收到，单聊通路已验证。",
        ],
    )
    def test_positive_readable(self, text: str):
        assert gate._is_readable_reply(text) is True

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "短",
            '{"runId":"x","status":"accepted"}',
            '{"injectedWorkspaceFiles":[]}',
        ],
    )
    def test_negative_not_readable(self, text: str):
        assert gate._is_readable_reply(text) is False


class TestRunGateReport:
    """run_gate 报告结构 · mock 避免依赖 live dashboard。"""

    def _mock_dispatch(self) -> dict:
        return {
            "ok": True,
            "mode": "president_cursor_proxy",
            "status": "completed",
            "taskId": "president-chat-order-test-001",
        }

    @patch("president_console_lib.president_submit")
    @patch.object(gate, "_count_replied", return_value=1)
    @patch.object(gate, "_read_journal_tail")
    @patch.object(gate, "_journal_line_count", return_value=10)
    @patch.object(gate, "_http_ok", return_value=(True, "status=200"))
    def test_report_ok_includes_timestamp_and_journal_readable(
        self, _http, _jcount, read_tail, _replied, submit
    ):
        read_tail.return_value = [
            {"kind": "openclaw_reply", "text": "单聊通路验证通过，journal 可读。"},
        ]
        submit.return_value = {"dispatch": self._mock_dispatch()}
        report = gate.run_gate(use_http=False)

        assert report["ok"] is True
        assert report["journal_readable"] is True
        assert report["runAt"]
        assert report["runAtTag"]
        assert any(c["id"] == "journal_readable" and c["ok"] for c in report["checks"])

    @patch("president_console_lib.president_submit")
    @patch.object(gate, "_count_replied", return_value=1)
    @patch.object(gate, "_read_journal_tail")
    @patch.object(gate, "_journal_line_count", return_value=10)
    @patch.object(gate, "_http_ok", return_value=(True, "status=200"))
    def test_report_fail_when_no_readable_reply(
        self, _http, _jcount, read_tail, _replied, submit
    ):
        read_tail.return_value = [
            {"kind": "openclaw_reply", "text": '{"runId":"x","status":"accepted"}'},
        ]
        submit.return_value = {"dispatch": self._mock_dispatch()}
        report = gate.run_gate(use_http=False)

        assert report["ok"] is False
        assert report["journal_readable"] is False
        assert "no readable AG reply" in " ".join(report["failures"])

    @patch("president_console_lib.president_submit")
    @patch.object(gate, "_count_replied", return_value=0)
    @patch.object(gate, "_read_journal_tail", return_value=[])
    @patch.object(gate, "_journal_line_count", return_value=0)
    @patch.object(gate, "_http_ok")
    def test_report_fail_when_dashboard_down(self, http_ok, _jcount, _read, _replied, submit):
        http_ok.side_effect = [(False, "Connection refused"), (False, "Connection refused")]
        submit.return_value = {"dispatch": self._mock_dispatch()}
        report = gate.run_gate(use_http=False)
        assert report["ok"] is False
        assert any("dashboard unavailable" in f for f in report["failures"])


class TestGateScriptContract:
    def test_gate_script_exists(self):
        assert GATE_SCRIPT.is_file()

    @patch.object(sys, "argv", ["president-single-chat-gate.py", "--gate"])
    @patch.object(gate, "run_gate", return_value={"ok": False, "failures": ["x"]})
    def test_main_gate_flag_exits_on_failure(self, _run):
        assert gate.main() == 1

    @patch.object(sys, "argv", ["president-single-chat-gate.py", "--gate"])
    @patch.object(
        gate,
        "run_gate",
        return_value={
            "ok": True,
            "journal_readable": True,
            "runAt": "2026-07-24T17:32:28+08:00",
            "checks": [],
        },
    )
    def test_main_gate_flag_ok(self, _run):
        assert gate.main() == 0
