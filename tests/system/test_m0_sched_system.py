"""B07 slice-integration · scheduler system tests (SYS-02, SYS-04)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))


def _load_vp():
    spec = importlib.util.spec_from_file_location(
        "vp_wo_run", VC / "scripts" / "vp-wo-run.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestSys02DispatchChain:
    def test_e2e_dispatch(self, sched_vc, monkeypatch):
        import cursor_agent_run_lib as carl
        import vcompany_paths

        monkeypatch.setattr(vcompany_paths, "VC", sched_vc)
        monkeypatch.setattr(carl, "VC", sched_vc)
        monkeypatch.setattr(carl, "ACTIVE", sched_vc / "data" / "active.json")
        monkeypatch.setattr(carl, "EXEC_DIR", sched_vc / "data" / "wo-agent-execution-state")
        monkeypatch.setattr(carl, "WO_DIR", sched_vc / "data" / "work-orders")
        monkeypatch.setattr(carl, "STATUS", sched_vc / "data" / "rs.json")
        monkeypatch.setattr(carl, "REGISTRY", sched_vc / "data" / "reg.json")
        monkeypatch.setattr(carl, "LOG", sched_vc / "data" / "log.jsonl")

        wo_id = "WO-SYS-01"
        node_id = "gate_m0_test_exec_01"
        wo = {
            "presidentBrief": {"oneLiner": "x"},
            "workflow": {
                "dag": [
                    {
                        "id": node_id,
                        "execKind": "vp_session",
                        "memberId": "ag-chenzhengqi",
                        "action": "测试",
                    }
                ]
            },
        }
        state = {
            "currentNodeId": node_id,
            "nodes": {node_id: {"status": "running"}},
        }

        (sched_vc / "data" / "work-orders").mkdir(parents=True, exist_ok=True)
        (sched_vc / "data" / "wo-agent-execution-state").mkdir(parents=True, exist_ok=True)
        (sched_vc / "data" / "work-orders" / f"{wo_id}.json").write_text(
            json.dumps(wo)
        )
        (sched_vc / "data" / "wo-agent-execution-state" / f"{wo_id}.json").write_text(
            json.dumps(state)
        )
        (sched_vc / "data" / "active.json").write_text(json.dumps({"woId": wo_id}))
        (sched_vc / "data" / "reg.json").write_text(json.dumps({"activeWoId": wo_id}))
        (sched_vc / "data" / "rs.json").write_text("{}")

        monkeypatch.setattr(carl, "is_cerebellum_paused", lambda: (False, None))

        t0 = time.monotonic()
        out = carl.tick_agent_executor()
        assert time.monotonic() - t0 < 5.0
        assert out.get("dispatched") or out.get("waitingDispatch")
        assert out.get("needs_wake") is False

        vwr = _load_vp()
        monkeypatch.setattr(vwr, "VC", sched_vc)
        monkeypatch.setattr(vwr, "EXEC_DIR", sched_vc / "data" / "wo-agent-execution-state")
        monkeypatch.setattr(vwr, "WO_DIR", sched_vc / "data" / "work-orders")
        st = vwr.build_status(wo_id=wo_id)
        assert st["currentNodeId"] == node_id
        assert st["memberId"] == "ag-chenzhengqi"
        assert st["waitingDispatch"]


class TestSys04FastSchedulerTick:
    def test_real_executor_tick_under_5s(self):
        t0 = time.monotonic()
        p = subprocess.run(
            [sys.executable, str(VC / "scripts" / "wo-agent-executor-tick.py")],
            cwd=VC,
            capture_output=True,
            text=True,
            timeout=8,
        )
        elapsed = time.monotonic() - t0
        assert elapsed < 5.0, f"tick too slow: {elapsed}s"
        assert p.returncode in (0, 1)
        body = json.loads(p.stdout) if p.stdout.strip() else {}
        assert body.get("needs_wake") is False or body.get("waitingDispatch") is True
