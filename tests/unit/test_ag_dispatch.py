from __future__ import annotations

import json
import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))


class TestAgDispatchInbox:
    def test_inbox_only_ok(self, sched_vc):
        import ag_dispatch

        r = ag_dispatch.dispatch_task(
            "ag-llama-agent",
            prompt="【测试】TC-WD-03",
            task_id="test-wo-dag-inbox-001",
            source="wo-dag",
            spawn_runtime=False,
        )
        assert r["ok"] is True
        assert r["path"].endswith("test-wo-dag-inbox-001.json")
        inbox = sched_vc / r["path"]
        assert inbox.is_file()
        body = json.loads(inbox.read_text(encoding="utf-8"))
        assert body["memberId"] == "ag-llama-agent"
        assert body["dispatchPath"] == "dispatcher.dispatch"
        assert body["source"] == "wo-dag"

    def test_empty_prompt_fail(self, sched_vc):
        import ag_dispatch

        r = ag_dispatch.dispatch_task("ag-llama-agent", prompt="", task_id="x")
        assert r["ok"] is False
        assert r["code"] == "preflight_fail"

    def test_spawn_fail_inbox_still_ok(self, sched_vc, monkeypatch):
        import ag_dispatch

        monkeypatch.setattr(
            ag_dispatch,
            "_spawn_runtime",
            lambda **k: {"ok": False, "error": "timed out"},
        )
        r = ag_dispatch.dispatch_task(
            "ag-llama-agent",
            prompt="【测试】C-07 spawn fail",
            task_id="spawn-fail-inbox-ok",
            source="wo-dag",
            spawn_runtime=True,
        )
        assert r["ok"] is True
        assert r.get("spawnOk") is False
        assert (sched_vc / r["path"]).is_file()
