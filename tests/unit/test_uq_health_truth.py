"""UQ-1~4 健康真实性：显示值↔loop/heartbeat 真源 fail-closed。"""
from __future__ import annotations

import importlib.util
import json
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


ag_loop_health_lib = _load_module("ag_loop_health_lib_uq", "ag_loop_health_lib.py")
sys.modules["ag_loop_health_lib"] = ag_loop_health_lib
operational_health_lib = _load_module("operational_health_lib_uq", "operational_health_lib.py")
sys.modules["operational_health_lib"] = operational_health_lib
president_channel_dispatch = _load_module(
    "president_channel_dispatch_uq", "president_channel_dispatch.py"
)

check_loop_health = ag_loop_health_lib.check_loop_health
build_ag_roster_health_check = operational_health_lib.build_ag_roster_health_check
check_meeting_seat_eligible = operational_health_lib.check_meeting_seat_eligible
deprecated_snapshot_consumed = operational_health_lib.deprecated_snapshot_consumed
enrich_agents_with_health = operational_health_lib.enrich_agents_with_health
resolve_agent_health = operational_health_lib.resolve_agent_health
list_routable_agents = president_channel_dispatch.list_routable_agents


REQUIRED_HEALTH_KEYS = {
    "memberId",
    "source",
    "truthRef",
    "ok",
    "heartbeatFresh",
    "severity",
}


@pytest.mark.uq_health_truth
class TestUQ1AgentsApiHealthFields:
    def test_list_routable_agents_every_agent_has_health(self):
        agents = list_routable_agents()
        assert agents, "expected online agents from president-channel-config"
        with_health = [a for a in agents if isinstance(a.get("health"), dict)]
        assert len(with_health) == len(agents), (
            f"withHealth={len(with_health)}/{len(agents)} — UQ-1 禁止健康字段全空"
        )
        for agent in agents:
            health = agent["health"]
            assert REQUIRED_HEALTH_KEYS <= set(health.keys()), health
            assert health["source"] in ("loop", "unknown"), health

    def test_enrich_unknown_ag_explicit_not_empty(self):
        agents = enrich_agents_with_health(
            [{"memberId": "ag-chenzhengfei", "label": "陈正飞"}]
        )
        health = agents[0]["health"]
        assert health["source"] == "unknown"
        assert health["ok"] is None
        assert health["severity"] == "UNKNOWN"
        assert health["reason"] == "no_loop_registry_entry"


@pytest.mark.uq_health_truth
class TestUQ2LoopFailClosed:
    def test_running_without_heartbeat_not_ok(self):
        fake = {
            "loopRunning": True,
            "heartbeatOk": False,
            "wakeUnconsumed": False,
            "rearmNeeded": False,
            "severity": "P2",
            "staleSec": None,
            "ok": False,
        }
        with patch.object(ag_loop_health_lib, "is_loop_running", return_value=True), patch.object(
            ag_loop_health_lib, "last_health", return_value=None
        ), patch.object(ag_loop_health_lib, "wake_unconsumed", return_value=False), patch.object(
            ag_loop_health_lib, "loop_rearm_needed", return_value=False
        ):
            out = check_loop_health("neuro")
        assert out["loopRunning"] is True
        assert out["heartbeatOk"] is False
        assert out["ok"] is False, "fail-open: running+no heartbeat must not be OK"

    def test_resolve_matches_loop_truth_for_neuro(self):
        loop_truth = {
            "role": "neuro",
            "ok": False,
            "heartbeatOk": False,
            "loopRunning": True,
            "severity": "P2",
            "staleSec": None,
            "rearmNeeded": False,
            "wakeUnconsumed": False,
        }
        with patch.object(operational_health_lib, "_loop_role_by_member", return_value={"ag-chenzhenggong": "neuro"}), patch.object(
            ag_loop_health_lib, "check_loop_health", return_value=loop_truth
        ):
            display = resolve_agent_health("ag-chenzhenggong")
        assert display["source"] == "loop"
        assert display["truthRef"] == "loop:neuro"
        assert display["ok"] is False
        assert display["heartbeatFresh"] is False
        assert display["loopRunning"] is True


@pytest.mark.uq_health_truth
class TestUQ3MeetingSeatFailClosed:
    def test_dead_heartbeat_not_eligible(self):
        health = {
            "memberId": "ag-chenfangsi",
            "source": "loop",
            "truthRef": "loop:chenfangsi",
            "ok": False,
            "heartbeatFresh": False,
            "loopRunning": True,
            "severity": "P2",
        }
        with patch.object(operational_health_lib, "resolve_agent_health", return_value=health):
            seat = check_meeting_seat_eligible("ag-chenfangsi")
        assert seat["eligible"] is False
        assert seat["reason"] == "heartbeat_stale"
        assert seat["health"]["heartbeatFresh"] is False

    def test_loop_ok_eligible(self):
        health = {
            "memberId": "ag-chenfangsi",
            "source": "loop",
            "truthRef": "loop:chenfangsi",
            "ok": True,
            "heartbeatFresh": True,
            "loopRunning": True,
            "severity": "OK",
        }
        with patch.object(operational_health_lib, "resolve_agent_health", return_value=health):
            seat = check_meeting_seat_eligible("ag-chenfangsi")
        assert seat["eligible"] is True
        assert seat["reason"] == "loop_ok"


@pytest.mark.uq_health_truth
class TestUQ4SnapshotIsolation:
    def test_operational_health_no_corpse_snapshot(self):
        assert deprecated_snapshot_consumed() is True

    def test_team_activity_ignores_deprecated_snapshot(self, tmp_path: Path):
        live = tmp_path / "team-channel-health.json"
        live.write_text(json.dumps({"ok": True}), encoding="utf-8")
        with patch.object(operational_health_lib, "VC", tmp_path), patch.object(
            operational_health_lib, "_load_json",
            side_effect=operational_health_lib._load_json,
        ), patch.object(operational_health_lib, "_TEAM_CHANNEL_HEALTH", live), patch.object(
            operational_health_lib, "_read_team_channel_health",
            return_value={"ok": True},
        ):
            out = operational_health_lib._collect_recent_team_activity()
        assert out["recent"] is True
        assert "team-channel-health ok" in out["signals"]


@pytest.mark.uq_health_truth
class TestDisplayMatchesTruthSource:
    def test_ag_roster_display_equals_resolve_agent_health(self):
        sample_agents = [
            {"memberId": "ag-chenfangsi", "displayName": "陈方思"},
            {"memberId": "ag-chenzhengfei", "displayName": "陈正飞"},
        ]
        truths = {
            "ag-chenfangsi": {
                "memberId": "ag-chenfangsi",
                "source": "loop",
                "truthRef": "loop:chenfangsi",
                "ok": True,
                "heartbeatFresh": True,
                "loopRunning": True,
                "severity": "OK",
            },
            "ag-chenzhengfei": {
                "memberId": "ag-chenzhengfei",
                "source": "unknown",
                "truthRef": "none",
                "ok": None,
                "heartbeatFresh": False,
                "severity": "UNKNOWN",
                "reason": "no_loop_registry_entry",
            },
        }
        with patch.object(
            operational_health_lib, "list_online_agents_for_health", return_value=sample_agents
        ), patch.object(
            operational_health_lib, "resolve_agent_health",
            side_effect=lambda mid: truths[mid],
        ):
            roster = build_ag_roster_health_check()
        agents = roster["detail"]["agents"]
        for row in agents:
            mid = row["memberId"]
            truth = truths[mid]
            assert row["ok"] == truth["ok"]
            assert row["heartbeatFresh"] == truth["heartbeatFresh"]
            assert row["source"] == truth["source"]
            assert row["truthRef"] == truth["truthRef"]
            assert row["health"] == truth
