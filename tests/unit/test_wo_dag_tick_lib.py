from __future__ import annotations

import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))

from wo_dag_tick_lib import (  # noqa: E402
    is_t1_dispatch_node,
    should_defer_verify_for_ag,
)


class TestT1DispatchNode:
    def test_vp_session_with_member(self):
        node = {"execKind": "vp_session", "memberId": "ag-llama-agent"}
        assert is_t1_dispatch_node(node) is True

    def test_vp_session_without_member(self):
        assert is_t1_dispatch_node({"execKind": "vp_session"}) is False

    def test_gate_shell_not_t1(self):
        node = {"execKind": "gate_shell", "memberId": "ag-llama-agent"}
        assert is_t1_dispatch_node(node) is False


class TestDeferVerify:
    def test_defer_when_dispatched_in_progress(self):
        node = {"execKind": "vp_session", "memberId": "ag-llama-agent"}
        state = {
            "nodes": {
                "n1": {
                    "dispatchTaskId": "t1",
                    "dispatchResult": {"ok": True, "path": "data/x/inbox/t1.json"},
                }
            }
        }
        rs = {"status": "in_progress"}
        assert should_defer_verify_for_ag(node=node, state=state, node_id="n1", run_status=rs)

    def test_no_defer_if_dispatch_not_effective(self):
        node = {"execKind": "vp_session", "memberId": "ag-llama-agent"}
        state = {"nodes": {"n1": {"dispatchTaskId": "t1", "dispatchResult": {"ok": False}}}}
        assert not should_defer_verify_for_ag(
            node=node, state=state, node_id="n1", run_status={"status": "in_progress"}
        )

    def test_no_defer_on_done(self):
        node = {"execKind": "vp_session", "memberId": "ag-llama-agent"}
        state = {"nodes": {"n1": {"dispatchTaskId": "t1"}}}
        assert should_defer_verify_for_ag(
            node=node, state=state, node_id="n1", run_status={"status": "done"}
        ) is False

    def test_no_defer_without_dispatch(self):
        node = {"execKind": "vp_session", "memberId": "ag-llama-agent"}
        assert should_defer_verify_for_ag(
            node=node, state={"nodes": {}}, node_id="n1", run_status={"status": "in_progress"}
        ) is False
