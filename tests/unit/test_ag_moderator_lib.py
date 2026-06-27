from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import ag_moderator_lib as mod

VC = Path(__file__).resolve().parents[2]


class TestModeratorMeetingLifecycle:
    def test_ensure_meeting_creates_json(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "MEETINGS", tmp_path)
        row = mod.ensure_meeting(
            meeting_id="test-m1",
            topic="topic",
            attendees=["ag-chenfangsi"],
        )
        assert row["meetingId"] == "test-m1"
        assert row["moderator"] == mod.MODERATOR
        assert row["secretary"] == mod.SECRETARY
        assert (tmp_path / "test-m1.json").is_file()

    def test_open_session_fail_closed_without_meeting(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "MEETINGS", tmp_path)
        r = mod.open_session("missing")
        assert r["ok"] is False
        assert r["error"] == "meeting_not_found"

    def test_open_session_transitions_to_in_session(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "MEETINGS", tmp_path)
        mod.ensure_meeting(meeting_id="m2", topic="t", attendees=["ag-a"])
        r = mod.open_session("m2")
        assert r["ok"] is True
        saved = json.loads((tmp_path / "m2.json").read_text(encoding="utf-8"))
        assert saved["state"] == "in_session"

    @patch("l5_runtime_adapter.invoke")
    def test_project_turn_appends_turns_and_invokes(self, mock_invoke, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, "MEETINGS", tmp_path)
        mod.ensure_meeting(meeting_id="m3", topic="t", attendees=["ag-chenfangsi"])
        mock_invoke.return_value = {"ok": True, "taskId": "turn-1", "profileId": "meeting"}

        r = mod.project_turn(
            meeting_id="m3",
            round_num=1,
            speaker_id="ag-chenfangsi",
            prompt="hello",
            task_id="turn-1",
        )
        assert r["invoke"]["ok"] is True
        turns = (tmp_path / "m3" / "turns.jsonl").read_text(encoding="utf-8").strip().splitlines()
        assert len(turns) == 1
        row = json.loads(turns[0])
        assert row["speakerRef"] == "ag-chenfangsi"
        assert row["round"] == 1
        mock_invoke.assert_called_once()
        task = mock_invoke.call_args.kwargs["task"]
        assert task["taskType"] == "turn"
        assert task["requires"]["profile"] == "meeting"
