from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from unittest.mock import patch

VC = Path("/home/cx/vcompany")
sys.path.insert(0, str(VC / "scripts"))


def _load_quad_gate():
    spec = importlib.util.spec_from_file_location(
        "quad_sync_room_gate",
        VC / "scripts" / "quad-sync-room-gate.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


class TestQuadGateProbeId:
    def test_probe_id_per_member(self):
        mod = _load_quad_gate()
        assert mod.probe_id_for("ag-chenfangsi") == "quad-gate-turn-invoke-chenfangsi"
        assert mod.probe_id_for("ag-chenfangzhu") == "quad-gate-turn-invoke-chenfangzhu"


class TestQuadGateLoopPreflight:
    def test_fail_when_loop_not_running(self):
        mod = _load_quad_gate()
        with patch.object(
            mod,
            "check_loop_health",
            return_value={"loopRunning": False, "rearmNeeded": True, "wakeUnconsumed": True},
        ):
            lh, err = mod._loop_preflight("ag-chenfangsi")
        assert err is not None
        assert "not running" in err
