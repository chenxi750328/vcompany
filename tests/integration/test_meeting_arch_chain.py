from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import ag_moderator_lib as mod
from quad_sync_room_lib import president_broadcast

VC = Path(__file__).resolve().parents[2]


class TestModeratorPresidentBroadcastTurns:
    @patch("l5_runtime_adapter.invoke")
    def test_projects_one_turn_per_attendee(self, mock_invoke, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "MEETINGS", tmp_path / "meetings")
        mock_invoke.return_value = {
            "ok": True,
            "taskId": "turn-x",
            "profileId": "meeting",
            "chain": "ide-auto",
            "route": "cursor-ide-auto",
        }
        mod.ensure_meeting(
            meeting_id=mod.QUAD_MEETING_ID,
            topic="probe",
            attendees=["ag-chenfangsi", "ag-chenfangzhu"],
        )
        mod.open_session(mod.QUAD_MEETING_ID)
        rows = mod.president_broadcast_turns(
            meeting_id=mod.QUAD_MEETING_ID,
            round_num=1,
            header="【探针】",
            attendees=["ag-chenfangsi", "ag-chenfangzhu"],
        )
        assert len(rows) == 2
        assert mock_invoke.call_count == 2
        meeting = json.loads((mod.MEETINGS / f"{mod.QUAD_MEETING_ID}.json").read_text(encoding="utf-8"))
        assert meeting["round"] == 1


class TestQuadSyncPresidentBroadcast:
    @patch("quad_sync_room_lib.list_meeting_candidates")
    @patch("l5_runtime_adapter.invoke")
    def test_uses_moderator_not_ag_dispatch(self, mock_invoke, mock_cands, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "MEETINGS", tmp_path / "meetings")
        mock_cands.return_value = [
            {
                "memberId": "ag-chenfangsi",
                "label": "陈方思",
                "role": "syseng",
                "ready": True,
                "reason": "",
                "defaultSelected": True,
            }
        ]
        mock_invoke.return_value = {
            "ok": True,
            "taskId": "turn-q",
            "profileId": "meeting",
            "chain": "cli-auto",
            "route": "headless:auto",
            "usedFallback": True,
        }
        with patch("quad_sync_room_lib._append", side_effect=lambda r: {**r, "ts": "now"}):
            r = president_broadcast(
                "集成探针",
                attendees=["ag-chenfangsi"],
                sync=True,
                sent_by="quad-gate",
            )
        assert r["ok"] is True
        assert r["proxySent"] is True
        assert r["sentBy"] == "quad-gate"
        assert r["meetingId"] == mod.QUAD_MEETING_ID
        assert mock_invoke.called
        assert (tmp_path / "meetings" / f"{mod.QUAD_MEETING_ID}.json").is_file()

    @patch("quad_sync_room_lib.list_meeting_candidates")
    @patch("l5_runtime_adapter.invoke")
    def test_at_mention_invokes_single_respondent(self, mock_invoke, mock_cands, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "MEETINGS", tmp_path / "meetings")
        mock_cands.return_value = [
            {
                "memberId": "ag-chenfangsi",
                "label": "陈方思",
                "role": "syseng",
                "ready": True,
                "reason": "",
                "defaultSelected": True,
            },
            {
                "memberId": "ag-chenfangzhu",
                "label": "陈方柱",
                "role": "arch",
                "ready": True,
                "reason": "",
                "defaultSelected": True,
            },
        ]
        mock_invoke.return_value = {
            "ok": True,
            "taskId": "turn-q",
            "profileId": "meeting",
            "chain": "ide-auto",
            "route": "cursor-ide-auto",
        }
        with patch("quad_sync_room_lib._append", side_effect=lambda r: {**r, "ts": "now"}):
            r = president_broadcast(
                "@陈方思 只问你",
                attendees=["ag-chenfangsi", "ag-chenfangzhu"],
                sync=True,
                sent_by="president-console",
            )
        assert r["respondents"] == ["ag-chenfangsi"]
        assert mock_invoke.call_count == 1
        assert r["proxySent"] is False
