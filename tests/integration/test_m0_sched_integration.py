from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))


def _load_carl():
    import cursor_agent_run_lib as carl

    return carl


class TestIntWd03Dispatch:
    def test_inbox_member_ag_llama(self, sched_vc):
        import ag_dispatch

        r = ag_dispatch.dispatch_task(
            "ag-llama-agent",
            prompt="INT-WD-03",
            task_id="int-wd-03",
            spawn_runtime=False,
        )
        assert r["ok"]
        body = json.loads((sched_vc / r["path"]).read_text(encoding="utf-8"))
        assert body["memberId"] == "ag-llama-agent"


class TestIntSchPolicy:
    def test_scheme_b_forbidden_in_policy(self):
        pol = json.loads((VC / "data/m0-vp-proxy-policy.json").read_text(encoding="utf-8"))
        assert "scheme_B" in pol.get("r1Ruling", {})
        assert "routine_needs_wake_to_vp_ide" in pol.get("forbidden", [])


class TestIntSchEmptyPrompt:
    def test_preflight_fail(self, sched_vc):
        import ag_dispatch

        assert ag_dispatch.dispatch_task("ag-llama-agent", prompt="", task_id="x")["ok"] is False
