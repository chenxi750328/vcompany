from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from bridge_meeting_lib import (
    _claim_task,
    _outbox_ok,
    ensure_meeting_outbox,
    route_meeting_task,
    run_meeting_chain,
    run_turn_chain,
)


class TestClaimTask:
    def test_claim_moves_inbox_to_processing(self, tmp_path):
        root = tmp_path / "bridge"
        inbox = root / "inbox"
        inbox.mkdir(parents=True)
        tf = inbox / "t1.json"
        tf.write_text("{}", encoding="utf-8")
        proc = _claim_task(root, "t1")
        assert proc is not None
        assert proc.parent.name == "processing"
        assert not tf.is_file()


class TestRunMeetingChain:
    @patch("bridge_meeting_lib._run_cli_auto")
    @patch("bridge_meeting_lib._wait_ide_outbox")
    @patch("bridge_meeting_lib._emit_ide_wake")
    @patch("bridge_meeting_lib.bridge_root_for_member")
    @patch("bridge_meeting_lib.channel_for_member")
    def test_ide_primary_success(
        self,
        mock_ch,
        mock_root,
        mock_wake,
        mock_wait,
        mock_cli,
        tmp_path,
    ):
        root = tmp_path / "chenfangsi"
        for sub in ("inbox", "processing", "outbox", "done"):
            (root / sub).mkdir(parents=True)
        (root / "inbox" / "t1.json").write_text(
            json.dumps({"id": "t1", "taskType": "turn", "prompt": "p"}),
            encoding="utf-8",
        )
        mock_root.return_value = root
        mock_ch.return_value = "chenfangsi"
        mock_wait.return_value = {"status": "done", "route": "cursor-ide-auto", "output": "OK"}

        r = run_meeting_chain("ag-chenfangsi", "t1")
        assert r["ok"] is True
        assert r["chain"] == "ide-primary"
        mock_cli.assert_not_called()
        assert (root / "done" / "t1.json").is_file()

    @patch("bridge_meeting_lib._run_cli_auto")
    @patch("bridge_meeting_lib._wait_ide_outbox")
    @patch("bridge_meeting_lib._emit_ide_wake")
    @patch("bridge_meeting_lib.bridge_root_for_member")
    @patch("bridge_meeting_lib.channel_for_member")
    def test_falls_back_to_cli_auto(
        self,
        mock_ch,
        mock_root,
        mock_wake,
        mock_wait,
        mock_cli,
        tmp_path,
    ):
        root = tmp_path / "chenfangsi"
        proc = root / "processing" / "t2.json"
        proc.parent.mkdir(parents=True)
        proc.write_text(json.dumps({"id": "t2", "prompt": "p"}), encoding="utf-8")
        mock_root.return_value = root
        mock_ch.return_value = "chenfangsi"
        mock_wait.return_value = None
        mock_cli.return_value = {
            "ok": True,
            "route": "headless:auto",
            "chain": "cli-auto",
            "usedFallback": True,
        }

        r = run_meeting_chain("ag-chenfangsi", "t2")
        assert r["ok"] is True
        assert r["chain"] == "cli-auto"
        assert mock_wake.call_count == 2
        mock_cli.assert_called_once()

    def test_not_bridge_member(self):
        with patch("bridge_meeting_lib.bridge_root_for_member", return_value=None):
            r = run_meeting_chain("ag-unknown", "t0")
        assert r["ok"] is False
        assert "not_bridge_member" in r["error"]

    def test_already_done_short_circuit(self, tmp_path):
        root = tmp_path / "chenfangsi"
        outbox = root / "outbox"
        outbox.mkdir(parents=True)
        (outbox / "t3.json").write_text(
            json.dumps({"status": "done", "route": "cursor-ide", "output": "done"}),
            encoding="utf-8",
        )
        with patch("bridge_meeting_lib.bridge_root_for_member", return_value=root):
            with patch("bridge_meeting_lib.channel_for_member", return_value="chenfangsi"):
                r = run_meeting_chain("ag-chenfangsi", "t3")
        assert r["ok"] is True
        assert r.get("alreadyDone") is True


class TestDeprecatedEntrypoints:
    @patch("bridge_meeting_lib.run_meeting_chain")
    def test_run_turn_chain_delegates(self, mock_run):
        mock_run.return_value = {"ok": True}
        assert run_turn_chain("ag-chenfangsi", "x")["ok"] is True
        mock_run.assert_called_once_with("ag-chenfangsi", "x")

    @patch("bridge_meeting_lib.run_turn_chain")
    def test_ensure_meeting_outbox_delegates(self, mock_run):
        mock_run.return_value = {"ok": True}
        assert ensure_meeting_outbox("ag-chenfangsi", "x")["ok"] is True
        mock_run.assert_called_once_with("ag-chenfangsi", "x")

    def test_route_meeting_task_skipped(self, tmp_path):
        tf = tmp_path / "t.json"
        tf.write_text("{}", encoding="utf-8")
        r = route_meeting_task(tf, "chenfangsi")
        assert r.get("skipped") is True
