from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))

import quad_sync_room_lib as qmod  # noqa: E402


class TestQuadOutboxFilter:
    def test_excludes_probe_outbox(self, tmp_path, monkeypatch):
        monkeypatch.setattr(qmod, "VC", tmp_path)
        monkeypatch.setattr(qmod, "ROOM_LOG", tmp_path / "data" / ".quad-sync-room.jsonl")
        monkeypatch.setattr(qmod, "TEAM", tmp_path / "data" / "team-members.json")

        odir = tmp_path / "data" / "chenfangsi" / "outbox"
        odir.mkdir(parents=True)
        (odir / "quad-gate-probe-fallback.json").write_text(
            json.dumps({"id": "quad-gate-probe-fallback", "output": "四方会 fallback 探针 PASS"}),
            encoding="utf-8",
        )
        (odir / "turn-quad-sync-room-r1-chenfangsi-20260627152433.json").write_text(
            json.dumps(
                {
                    "id": "turn-quad-sync-room-r1-chenfangsi-20260627152433",
                    "output": "总裁好，我是陈方思。",
                    "route": "cursor-ide-auto",
                    "meetingId": "quad-sync-room",
                    "finishedAt": "2026-06-27T15:31:01+08:00",
                }
            ),
            encoding="utf-8",
        )
        (odir / "turn-quad-fake-cli.json").write_text(
            json.dumps(
                {
                    "id": "turn-quad-sync-room-r9-chenfangsi-fake",
                    "output": "CLI 假冒回复",
                    "route": "headless:auto",
                    "meetingId": "quad-sync-room",
                }
            ),
            encoding="utf-8",
        )

        room = tmp_path / "data" / ".quad-sync-room.jsonl"
        room.parent.mkdir(parents=True, exist_ok=True)
        room.write_text(
            json.dumps(
                {
                    "kind": "dispatch",
                    "taskId": "turn-quad-sync-room-r1-chenfangsi-20260627152433",
                    "ts": "2026-06-27T15:31:58+08:00",
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

        with patch.object(qmod, "_load_team_members", return_value=[]):
            with patch.object(qmod, "_outbox_dir", return_value=odir):
                rows = qmod._outbox_replies(attendee_ids=("ag-chenfangsi",), limit=10)

        texts = [r["text"] for r in rows]
        assert any("陈方思" in t for t in texts)
        assert not any("探针 PASS" in t for t in texts)
        assert not any("CLI 假冒" in t for t in texts)
        assert all(str(r.get("route") or "").startswith("cursor-ide") for r in rows)
