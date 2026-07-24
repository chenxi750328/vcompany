"""B06 会议域交付 · 会议闭环 gate 正/负样本（TDD）。"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

VC = Path(__file__).resolve().parents[2]
_GATE_PATH = VC / "scripts" / "quad-sync-room-gate.py"
_spec = importlib.util.spec_from_file_location("quad_sync_room_gate", _GATE_PATH)
assert _spec and _spec.loader
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)

MEETING_ID = "test-meeting-loop"
OR_REF = "OR-MEETING-001"
WO_REF = "WO-MGMT-TR1-QUAD-SYNC"


def _write_meeting(root: Path, *, state: str = "closed", with_history: bool = True) -> None:
    row = {
        "meetingId": MEETING_ID,
        "topic": "B06 probe",
        "attendees": ["ag-chenfangsi", "ag-chenfangzhu"],
        "moderator": "human-vp",
        "secretary": "human-vp",
        "woId": WO_REF,
        "state": state,
        "round": 2,
        "createdAt": "2026-07-24T10:00:00+08:00",
        "openedAt": "2026-07-24T10:01:00+08:00",
        "updatedAt": "2026-07-24T10:05:00+08:00",
    }
    if state == "closed":
        row["closedAt"] = "2026-07-24T10:05:00+08:00"
    if with_history:
        row["stateHistory"] = [
            {"state": "open", "at": "2026-07-24T10:00:00+08:00"},
            {"state": "in_session", "at": "2026-07-24T10:01:00+08:00"},
            {"state": "closed", "at": "2026-07-24T10:05:00+08:00"},
        ]
    gate.write_meeting_json(root, MEETING_ID, row)


def _write_turns(root: Path, *, rounds: int = 2, speakers: tuple[str, ...] = ("ag-chenfangsi", "ag-chenfangzhu")) -> None:
    rows = []
    for rnd in range(1, rounds + 1):
        for sp in speakers:
            rows.append(
                {
                    "meetingId": MEETING_ID,
                    "round": rnd,
                    "speakerRef": sp,
                    "taskId": f"turn-{MEETING_ID}-r{rnd}-{sp.split('-')[-1]}",
                    "promptHead": f"【B06探针·R{rnd}】{sp} 发言不少于八字",
                    "text": f"{sp} 对总裁问题给出可读回复 R{rnd}",
                    "ts": f"2026-07-24T10:0{rnd}:00+08:00",
                }
            )
    gate.write_turns_jsonl(root, MEETING_ID, rows)


def _write_minutes(root: Path) -> None:
    gate.write_minutes_json(
        root,
        MEETING_ID,
        {
            "meetingId": MEETING_ID,
            "secretary": "human-vp",
            "producedAt": "2026-07-24T10:05:30+08:00",
            "summary": "两轮发言后秘书归档纪要",
            "resolutions": [
                {"ref": OR_REF, "kind": "OR", "text": "确认 OR-MEETING-001 多方会链路"},
                {"ref": WO_REF, "kind": "WO", "text": "继续 WO-MGMT-TR1-QUAD-SYNC 验收"},
            ],
        },
    )


@pytest.fixture()
def meetings_root(tmp_path: Path) -> Path:
    root = tmp_path / "meetings"
    root.mkdir()
    return root


class TestMeetingLoopValidation:
    def test_validate_passes_complete_loop(self, meetings_root: Path) -> None:
        _write_meeting(meetings_root)
        _write_turns(meetings_root)
        _write_minutes(meetings_root)
        ok, issues, report = gate.validate_meeting_loop(meetings_root, MEETING_ID)
        assert ok is True
        assert issues == []
        assert report["turnRounds"] >= 2
        assert report["agSpeakers"] >= 2
        assert report["hasMinutes"] is True
        assert report["resolutionRefs"]

    def test_validate_fails_in_session_without_close(self, meetings_root: Path) -> None:
        _write_meeting(meetings_root, state="in_session", with_history=False)
        _write_turns(meetings_root)
        _write_minutes(meetings_root)
        ok, issues, _ = gate.validate_meeting_loop(meetings_root, MEETING_ID)
        assert ok is False
        assert any("closed" in i.lower() or "state" in i.lower() for i in issues)

    def test_validate_fails_single_round(self, meetings_root: Path) -> None:
        _write_meeting(meetings_root)
        _write_turns(meetings_root, rounds=1)
        _write_minutes(meetings_root)
        ok, issues, _ = gate.validate_meeting_loop(meetings_root, MEETING_ID)
        assert ok is False
        assert any("round" in i.lower() for i in issues)

    def test_validate_fails_single_ag(self, meetings_root: Path) -> None:
        _write_meeting(meetings_root)
        _write_turns(meetings_root, speakers=("ag-chenfangzhu",))
        _write_minutes(meetings_root)
        ok, issues, _ = gate.validate_meeting_loop(meetings_root, MEETING_ID)
        assert ok is False
        assert any("ag" in i.lower() or "speaker" in i.lower() for i in issues)

    def test_validate_fails_missing_minutes(self, meetings_root: Path) -> None:
        _write_meeting(meetings_root)
        _write_turns(meetings_root)
        ok, issues, _ = gate.validate_meeting_loop(meetings_root, MEETING_ID)
        assert ok is False
        assert any("minute" in i.lower() for i in issues)

    def test_validate_fails_seat_count_only(self, meetings_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """禁仅就绪席位统计计绿：无 turns/minutes 时不得 PASS。"""

        def _fake_candidates(*_a, **_k):
            return [
                {"memberId": "ag-chenfangsi", "ready": True},
                {"memberId": "ag-chenfangzhu", "ready": True},
            ]

        monkeypatch.setattr(gate, "list_meeting_candidates", _fake_candidates)
        ok, issues, report = gate.validate_meeting_loop(meetings_root, MEETING_ID)
        assert ok is False
        assert report.get("seatOnlyWouldPass") is True
        assert any("seat" in i.lower() or "turn" in i.lower() for i in issues)


class TestMeetingLoopEnsure:
    def test_ensure_builds_closed_loop_idempotent(self, meetings_root: Path) -> None:
        first = gate.ensure_meeting_loop(meetings_root, MEETING_ID)
        ok1, issues1, _ = gate.validate_meeting_loop(meetings_root, MEETING_ID)
        second = gate.ensure_meeting_loop(meetings_root, MEETING_ID)
        ok2, issues2, _ = gate.validate_meeting_loop(meetings_root, MEETING_ID)
        assert ok1 is True, issues1
        assert ok2 is True, issues2
        assert first["changed"] is True
        assert second["changed"] is False


class TestGateCli:
    def test_gate_json_passes_with_complete_fixture(self, meetings_root: Path) -> None:
        _write_meeting(meetings_root)
        _write_turns(meetings_root)
        _write_minutes(meetings_root)
        report = gate.run_gate(meetings_root_override=meetings_root, meeting_id_override=MEETING_ID)
        assert report["ok"] is True
        blob = json.dumps(report, ensure_ascii=False)
        assert '"ok": true' in blob or '"ok": true' in blob.replace(" ", "")

    def test_gate_script_supports_gate_and_json_flags(self, meetings_root: Path, tmp_path: Path) -> None:
        _write_meeting(meetings_root)
        _write_turns(meetings_root)
        _write_minutes(meetings_root)
        env = {"QUAD_SYNC_MEETINGS_ROOT": str(meetings_root), "QUAD_SYNC_MEETING_ID": MEETING_ID}
        script = VC / "scripts" / "quad-sync-room-gate.py"
        proc = subprocess.run(
            [sys.executable, str(script), "--gate", "--json"],
            cwd=str(VC),
            capture_output=True,
            text=True,
            env={**os.environ, **env},
            check=False,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        payload = json.loads(proc.stdout)
        assert payload.get("ok") is True
