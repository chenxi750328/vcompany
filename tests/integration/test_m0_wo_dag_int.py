from __future__ import annotations

import json
import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))

import cursor_agent_run_lib as carl


class TestIntWdGateShellPass:
    """INT-WD-01 · gate_shell verify PASS → advance"""

    def test_verify_pass_advances(self, sched_vc, monkeypatch):
        import vcompany_paths

        wo_id = "WO-GATE-PASS"
        n1, n2 = "gate_a", "gate_b"
        monkeypatch.setattr(vcompany_paths, "VC", sched_vc)
        monkeypatch.setattr(carl, "VC", sched_vc)
        monkeypatch.setattr(carl, "ACTIVE", sched_vc / "data" / "active.json")
        monkeypatch.setattr(carl, "EXEC_DIR", sched_vc / "data" / "wo-agent-execution-state")
        monkeypatch.setattr(carl, "WO_DIR", sched_vc / "data" / "work-orders")
        monkeypatch.setattr(carl, "STATUS", sched_vc / "data" / "rs.json")
        monkeypatch.setattr(carl, "REGISTRY", sched_vc / "data" / "reg.json")

        wo = {
            "workflow": {
                "dag": [
                    {"id": n1, "execKind": "gate_shell", "verify": {"command": "true"}},
                    {"id": n2, "execKind": "gate_shell", "verify": {"command": "true"}},
                ]
            }
        }
        state = {"woId": wo_id, "currentNodeId": n1, "nodes": {n1: {"status": "pending"}, n2: {"status": "pending"}}}
        (sched_vc / "data" / "work-orders").mkdir(parents=True, exist_ok=True)
        (sched_vc / "data" / "wo-agent-execution-state").mkdir(parents=True, exist_ok=True)
        (sched_vc / "data" / "work-orders" / f"{wo_id}.json").write_text(json.dumps(wo))
        (sched_vc / "data" / "wo-agent-execution-state" / f"{wo_id}.json").write_text(json.dumps(state))
        (sched_vc / "data" / "active.json").write_text(json.dumps({"woId": wo_id}))
        (sched_vc / "data" / "reg.json").write_text(json.dumps({"activeWoId": wo_id}))
        (sched_vc / "data" / "rs.json").write_text("{}")
        monkeypatch.setattr(carl, "is_cerebellum_paused", lambda: (False, None))

        out = carl.tick_agent_executor()
        assert out.get("nodeDone") == n1
        assert out.get("currentNodeId") == n2
        assert out.get("stalled") is not True


class TestIntWdAdvanceToT1NoWake:
    """C-02 · gate_shell PASS → T1 下一节点不 routine needs_wake"""

    def test_gate_to_t1_no_wake_then_dispatch(self, sched_vc, monkeypatch):
        import vcompany_paths

        wo_id = "WO-GATE-T1"
        n1, n2 = "gate_a", "gate_m0_test_exec_01"
        monkeypatch.setattr(vcompany_paths, "VC", sched_vc)
        monkeypatch.setattr(carl, "VC", sched_vc)
        monkeypatch.setattr(carl, "ACTIVE", sched_vc / "data" / "active.json")
        monkeypatch.setattr(carl, "EXEC_DIR", sched_vc / "data" / "wo-agent-execution-state")
        monkeypatch.setattr(carl, "WO_DIR", sched_vc / "data" / "work-orders")
        monkeypatch.setattr(carl, "STATUS", sched_vc / "data" / "rs.json")
        monkeypatch.setattr(carl, "REGISTRY", sched_vc / "data" / "reg.json")

        wo = {
            "workflow": {
                "dag": [
                    {"id": n1, "execKind": "gate_shell", "verify": {"command": "true"}},
                    {
                        "id": n2,
                        "execKind": "vp_session",
                        "memberId": "ag-llama-agent",
                        "action": "t",
                    },
                ]
            }
        }
        state = {"woId": wo_id, "currentNodeId": n1, "nodes": {n1: {"status": "pending"}, n2: {"status": "pending"}}}
        (sched_vc / "data" / "work-orders").mkdir(parents=True, exist_ok=True)
        (sched_vc / "data" / "wo-agent-execution-state").mkdir(parents=True, exist_ok=True)
        (sched_vc / "data" / "work-orders" / f"{wo_id}.json").write_text(json.dumps(wo))
        (sched_vc / "data" / "wo-agent-execution-state" / f"{wo_id}.json").write_text(json.dumps(state))
        (sched_vc / "data" / "active.json").write_text(json.dumps({"woId": wo_id}))
        (sched_vc / "data" / "reg.json").write_text(json.dumps({"activeWoId": wo_id}))
        (sched_vc / "data" / "rs.json").write_text("{}")
        monkeypatch.setattr(carl, "is_cerebellum_paused", lambda: (False, None))

        out1 = carl.tick_agent_executor()
        assert out1.get("nodeDone") == n1
        assert out1.get("currentNodeId") == n2
        assert out1.get("needs_wake") is False

        out2 = carl.tick_agent_executor()
        assert out2.get("needs_wake") is False
        assert out2.get("dispatched") or out2.get("waitingDispatch")


class TestIntWdGateShellFail:
    """INT-WD-02 · verify FAIL → stall；不 routine wake VP"""

    def test_verify_fail_stalls(self, sched_vc, monkeypatch):
        import vcompany_paths

        wo_id = "WO-GATE-FAIL"
        node_id = "gate_fail"
        monkeypatch.setattr(vcompany_paths, "VC", sched_vc)
        monkeypatch.setattr(carl, "VC", sched_vc)
        monkeypatch.setattr(carl, "ACTIVE", sched_vc / "data" / "active.json")
        monkeypatch.setattr(carl, "EXEC_DIR", sched_vc / "data" / "wo-agent-execution-state")
        monkeypatch.setattr(carl, "WO_DIR", sched_vc / "data" / "work-orders")
        monkeypatch.setattr(carl, "STATUS", sched_vc / "data" / "rs.json")
        monkeypatch.setattr(carl, "REGISTRY", sched_vc / "data" / "reg.json")

        wo = {
            "workflow": {
                "dag": [{"id": node_id, "execKind": "gate_shell", "verify": {"command": "false"}}]
            }
        }
        state = {"woId": wo_id, "currentNodeId": node_id, "nodes": {node_id: {"status": "pending"}}}
        (sched_vc / "data" / "work-orders").mkdir(parents=True, exist_ok=True)
        (sched_vc / "data" / "wo-agent-execution-state").mkdir(parents=True, exist_ok=True)
        (sched_vc / "data" / "work-orders" / f"{wo_id}.json").write_text(json.dumps(wo))
        (sched_vc / "data" / "wo-agent-execution-state" / f"{wo_id}.json").write_text(json.dumps(state))
        (sched_vc / "data" / "active.json").write_text(json.dumps({"woId": wo_id}))
        (sched_vc / "data" / "reg.json").write_text(json.dumps({"activeWoId": wo_id}))
        (sched_vc / "data" / "rs.json").write_text("{}")
        monkeypatch.setattr(carl, "is_cerebellum_paused", lambda: (False, None))

        out = carl.tick_agent_executor()
        assert out.get("verifyFailed")
        assert out.get("stalled")
        assert out.get("needs_wake") is False


class TestIntWdDeferVerify:
    def test_no_verify_when_dispatched(self, sched_vc, monkeypatch):
        import vcompany_paths

        wo_id = "WO-INT-DEFER"
        node_id = "gate_m0_test_exec_01"
        monkeypatch.setattr(vcompany_paths, "VC", sched_vc)
        monkeypatch.setattr(carl, "VC", sched_vc)
        monkeypatch.setattr(carl, "ACTIVE", sched_vc / "data" / "cursor-active-work-order.json")
        monkeypatch.setattr(carl, "EXEC_DIR", sched_vc / "data" / "wo-agent-execution-state")
        monkeypatch.setattr(carl, "WO_DIR", sched_vc / "data" / "work-orders")
        monkeypatch.setattr(carl, "STATUS", sched_vc / "data" / "cursor-agent-run-status.json")
        monkeypatch.setattr(carl, "REGISTRY", sched_vc / "data" / "agent-executor-registry.json")

        wo = {
            "workflow": {
                "dag": [
                    {
                        "id": node_id,
                        "execKind": "vp_session",
                        "memberId": "ag-llama-agent",
                        "action": "t",
                    }
                ]
            }
        }
        state = {
            "currentNodeId": node_id,
            "nodes": {
                node_id: {
                    "dispatchTaskId": "d1",
                    "status": "running",
                    "dispatchResult": {"ok": True, "path": "data/llama-agent/inbox/d1.json"},
                }
            },
        }
        for d in ("work-orders", "wo-agent-execution-state"):
            (sched_vc / "data" / d).mkdir(parents=True, exist_ok=True)
        (sched_vc / "data" / "work-orders" / f"{wo_id}.json").write_text(json.dumps(wo))
        (sched_vc / "data" / "wo-agent-execution-state" / f"{wo_id}.json").write_text(json.dumps(state))
        (sched_vc / "data" / "cursor-active-work-order.json").write_text(json.dumps({"woId": wo_id}))
        (sched_vc / "data" / "agent-executor-registry.json").write_text(json.dumps({"activeWoId": wo_id}))
        (sched_vc / "data" / "cursor-agent-run-status.json").write_text(
            json.dumps({"status": "in_progress", "nodeId": node_id, "woId": wo_id})
        )
        calls = {"n": 0}

        def _fake_verify(_node):
            calls["n"] += 1
            return {"ok": False}

        monkeypatch.setattr(carl, "run_verify", _fake_verify)
        monkeypatch.setattr(carl, "is_cerebellum_paused", lambda: (False, None))
        out = carl.tick_agent_executor()
        assert calls["n"] == 0
        assert out.get("waitingAgent")
        assert out.get("needs_wake") is False


class TestIntWdDispatchFailRetry:
    def test_failed_dispatch_no_task_id_then_retry(self, sched_vc, monkeypatch):
        import ag_dispatch
        import cursor_agent_run_lib as carl
        import vcompany_paths

        calls = {"n": 0}

        def _fail_once(*a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"ok": False, "error": "preflight_fail"}
            return {"ok": True, "path": "data/llama-agent/inbox/retry.json", "route": "inbox-fallback"}

        monkeypatch.setattr(vcompany_paths, "VC", sched_vc)
        monkeypatch.setattr(carl, "VC", sched_vc)
        monkeypatch.setattr(carl, "ACTIVE", sched_vc / "data" / "active.json")
        monkeypatch.setattr(carl, "EXEC_DIR", sched_vc / "data" / "wo-agent-execution-state")
        monkeypatch.setattr(carl, "WO_DIR", sched_vc / "data" / "work-orders")
        monkeypatch.setattr(carl, "STATUS", sched_vc / "data" / "rs.json")
        monkeypatch.setattr(carl, "REGISTRY", sched_vc / "data" / "reg.json")
        monkeypatch.setattr(ag_dispatch, "dispatch_task", _fail_once)

        wo_id = "WO-FAIL-RETRY"
        node_id = "gate_m0_test_exec_01"
        wo = {
            "workflow": {
                "dag": [
                    {
                        "id": node_id,
                        "execKind": "vp_session",
                        "memberId": "ag-llama-agent",
                        "action": "t",
                    }
                ]
            }
        }
        state = {"currentNodeId": node_id, "nodes": {node_id: {"status": "running"}}}
        (sched_vc / "data" / "work-orders").mkdir(parents=True, exist_ok=True)
        (sched_vc / "data" / "wo-agent-execution-state").mkdir(parents=True, exist_ok=True)
        (sched_vc / "data" / "work-orders" / f"{wo_id}.json").write_text(json.dumps(wo))
        (sched_vc / "data" / "wo-agent-execution-state" / f"{wo_id}.json").write_text(json.dumps(state))
        (sched_vc / "data" / "active.json").write_text(json.dumps({"woId": wo_id}))
        (sched_vc / "data" / "reg.json").write_text(json.dumps({"activeWoId": wo_id}))
        (sched_vc / "data" / "rs.json").write_text("{}")
        monkeypatch.setattr(carl, "is_cerebellum_paused", lambda: (False, None))

        out1 = carl.tick_agent_executor()
        assert out1.get("dispatchFailed")
        assert out1.get("needs_wake") is True
        ent1 = json.loads((sched_vc / "data" / "wo-agent-execution-state" / f"{wo_id}.json").read_text())
        assert "dispatchTaskId" not in ent1["nodes"][node_id]

        out2 = carl.tick_agent_executor()
        assert out2.get("dispatched") or out2.get("waitingDispatch")
        assert out2.get("needs_wake") is False


class TestIntWdWaitingDispatchIdle:
    def test_second_tick_waiting(self, sched_vc, monkeypatch):
        import vcompany_paths

        wo_id = "WO-WAIT"
        node_id = "n1"
        monkeypatch.setattr(vcompany_paths, "VC", sched_vc)
        monkeypatch.setattr(carl, "VC", sched_vc)
        monkeypatch.setattr(carl, "ACTIVE", sched_vc / "data" / "active.json")
        monkeypatch.setattr(carl, "EXEC_DIR", sched_vc / "data" / "wo-agent-execution-state")
        monkeypatch.setattr(carl, "WO_DIR", sched_vc / "data" / "work-orders")
        monkeypatch.setattr(carl, "STATUS", sched_vc / "data" / "rs.json")
        monkeypatch.setattr(carl, "REGISTRY", sched_vc / "data" / "reg.json")

        wo = {
            "workflow": {
                "dag": [{"id": node_id, "execKind": "vp_session", "memberId": "ag-llama-agent"}]
            }
        }
        state = {
            "currentNodeId": node_id,
            "nodes": {
                node_id: {
                    "dispatchTaskId": "t1",
                    "status": "running",
                    "dispatchResult": {"ok": True, "path": "data/llama-agent/inbox/t1.json"},
                }
            },
        }
        (sched_vc / "data" / "work-orders").mkdir(parents=True, exist_ok=True)
        (sched_vc / "data" / "wo-agent-execution-state").mkdir(parents=True, exist_ok=True)
        (sched_vc / "data" / "work-orders" / f"{wo_id}.json").write_text(json.dumps(wo))
        (sched_vc / "data" / "wo-agent-execution-state" / f"{wo_id}.json").write_text(json.dumps(state))
        (sched_vc / "data" / "active.json").write_text(json.dumps({"woId": wo_id}))
        (sched_vc / "data" / "reg.json").write_text(json.dumps({"activeWoId": wo_id}))
        (sched_vc / "data" / "rs.json").write_text("{}")
        monkeypatch.setattr(carl, "is_cerebellum_paused", lambda: (False, None))
        out = carl.tick_agent_executor()
        assert out.get("waitingDispatch")
        assert out.get("needs_wake") is False
