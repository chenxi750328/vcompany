"""UQ 健康真实性集成：会议入席 ↔ loop 真源。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

WORKTREE = Path("/home/cx/.cursor/worktrees/integration-m0-runtime")
SCRIPTS = WORKTREE / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def _load_module(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / rel)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


operational_health_lib = _load_module("operational_health_lib_uq_int", "operational_health_lib.py")
sys.modules["operational_health_lib"] = operational_health_lib
quad_sync_room_lib = _load_module("quad_sync_room_lib_uq_int", "quad_sync_room_lib.py")
list_meeting_candidates = quad_sync_room_lib.list_meeting_candidates


@pytest.mark.uq_health_truth
class TestUQ3MeetingCandidatesIntegration:
    def test_chenfangsi_dead_heartbeat_not_ready(self):
        health = {
            "memberId": "ag-chenfangsi",
            "source": "loop",
            "truthRef": "loop:chenfangsi",
            "ok": False,
            "heartbeatFresh": False,
            "loopRunning": True,
            "severity": "P2",
        }
        ready = {"ok": True, "reason": "ready"}
        with patch.object(
            quad_sync_room_lib, "_load_team_members",
            return_value=[
                {
                    "memberId": "ag-chenfangsi",
                    "memberType": "ag",
                    "displayName": "陈方思",
                    "orgRole": "syseng",
                    "channel": "IDE",
                }
            ],
        ), patch(
            "ag_readiness_lib.check_openclaw_member_ready", return_value=ready
        ), patch.object(
            operational_health_lib, "check_meeting_seat_eligible",
            return_value={"eligible": False, "reason": "heartbeat_stale", "health": health},
        ), patch("scheduler_lib.load_registered_openclaw_agents", return_value=set()):
            rows = list_meeting_candidates(refresh_registry=False)
        assert len(rows) == 1
        assert rows[0]["ready"] is False
        assert rows[0]["reason"] == "heartbeat_stale"
        assert rows[0]["health"]["heartbeatFresh"] is False

    def test_chenfangsi_healthy_ready(self):
        health = {
            "memberId": "ag-chenfangsi",
            "source": "loop",
            "truthRef": "loop:chenfangsi",
            "ok": True,
            "heartbeatFresh": True,
            "loopRunning": True,
            "severity": "OK",
        }
        ready = {"ok": True, "reason": "ready"}
        with patch.object(
            quad_sync_room_lib, "_load_team_members",
            return_value=[
                {
                    "memberId": "ag-chenfangsi",
                    "memberType": "ag",
                    "displayName": "陈方思",
                    "orgRole": "syseng",
                    "channel": "IDE",
                }
            ],
        ), patch(
            "ag_readiness_lib.check_openclaw_member_ready", return_value=ready
        ), patch.object(
            operational_health_lib, "check_meeting_seat_eligible",
            return_value={"eligible": True, "reason": "loop_ok", "health": health},
        ), patch("scheduler_lib.load_registered_openclaw_agents", return_value=set()):
            rows = list_meeting_candidates(refresh_registry=False)
        assert rows[0]["ready"] is True
        assert rows[0]["health"]["ok"] is True
