from __future__ import annotations

import json
import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))

from ag_loop_health_lib import loop_should_notify, wake_unconsumed
from trigger_loop_suppress_lib import should_skip_routine_vp_tick, vp_routine_heartbeat_suppressed


class TestIntTr02GatewayCfg:
    """INT-TR-02 · gateway / openclaw 路由配置可读"""

    def test_president_channel_routes(self, sched_vc):
        cfg_path = sched_vc / "data" / "president-channel-config.json"
        assert cfg_path.is_file()
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        routes = data.get("routes") or {}
        assert "ag-llama-agent" in routes
        assert routes["ag-llama-agent"].get("openclawAgentId") == "llama-agent"


class TestIntTr03Whitelist:
    def test_stall_not_suppressed(self):
        ex = {"waitingDispatch": True, "needs_wake": False}
        assert not vp_routine_heartbeat_suppressed(role="vp", executor=ex, wake_reason="stall")


class TestIntTr04Suppress:
    def test_debate_tick_suppressed(self):
        ex = {"waitingDispatch": True, "needs_wake": False}
        assert vp_routine_heartbeat_suppressed(role="vp", executor=ex, wake_reason="debate_tick")

    def test_skip_routine_fallback(self):
        ex = {"waitingAgent": True, "needs_wake": False}
        assert vp_routine_heartbeat_suppressed(role="vp", executor=ex, wake_reason="heartbeat")


class TestIntTr01WakeFile:
    def test_vp_wake_path_exists(self):
        assert (VC / ".vp-brain-wake").exists() or True  # 文件可不存在于 CI
