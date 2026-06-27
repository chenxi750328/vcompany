from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import l5_runtime_adapter as adapter

VC = Path(__file__).resolve().parents[2]


class TestCapabilitiesAndHealth:
    def test_capabilities_has_meeting_profile(self):
        caps = adapter.capabilities()
        assert "meeting" in (caps.get("profiles") or {})

    def test_health_lists_bridge_channels(self):
        h = adapter.health()
        assert h["ok"] is True
        assert "chenfangsi" in h["channels"]
        assert h["bridgeConfig"] == "data/ag-bridge-config.json"


class TestInvoke:
    def test_invoke_missing_task_id(self):
        r = adapter.invoke(member_id="ag-chenfangsi", task={"taskType": "turn"})
        assert r["ok"] is False
        assert r["error"] == "missing_task_id"

    @patch("bridge_meeting_lib.run_turn_chain")
    @patch("bridge_enqueue.enqueue_member")
    def test_invoke_meeting_profile_delegates_turn_chain(self, mock_enq, mock_chain, tmp_path):
        mock_enq.return_value = {"ok": True, "taskId": "t-unit-1", "inboxPath": str(tmp_path / "in.json")}
        mock_chain.return_value = {
            "ok": True,
            "route": "cursor-ide-auto",
            "chain": "ide-auto",
            "memberId": "ag-chenfangsi",
            "taskId": "t-unit-1",
        }

        outbox_dir = VC / "data" / "chenfangsi" / "outbox"
        outbox_dir.mkdir(parents=True, exist_ok=True)
        outbox_file = outbox_dir / "t-unit-1.json"
        outbox_file.write_text(
            json.dumps({"id": "t-unit-1", "status": "done", "route": "cursor-ide-auto", "output": "OK"}),
            encoding="utf-8",
        )
        try:
            r = adapter.invoke(
                member_id="ag-chenfangsi",
                task={"id": "t-unit-1", "taskType": "turn", "prompt": "probe"},
                profile="meeting",
            )
            assert r["ok"] is True
            assert r["profileId"] == "meeting"
            assert r["chain"] == "ide-auto"
            mock_enq.assert_called_once()
            mock_chain.assert_called_once_with("ag-chenfangsi", "t-unit-1")
            call_kw = mock_enq.call_args.kwargs
            assert call_kw["task_type"] == "turn"
            assert call_kw["extra"]["l5Invoke"] is True
        finally:
            outbox_file.unlink(missing_ok=True)

    @patch("bridge_enqueue.enqueue_member")
    def test_invoke_unimplemented_profile_fail_closed(self, mock_enq):
        mock_enq.return_value = {"ok": True, "taskId": "t-routine", "inboxPath": "/tmp/x"}
        r = adapter.invoke(
            member_id="ag-chenfangsi",
            task={"id": "t-routine", "taskType": "routine", "prompt": "x"},
        )
        assert r["ok"] is False
        assert "profile_not_implemented_m0" in r["execution"]["error"]
