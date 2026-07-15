"""Isolation fixtures for M0 system tests (sched_vc temp VC root)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

VC_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def sched_vc(tmp_path, monkeypatch):
    vc = tmp_path
    slug = vc / "data" / "chenzhengqi"
    slug.mkdir(parents=True)
    (slug / "AGENTS.md").write_text("# test ag\n")
    (slug / "outbox").mkdir()
    (slug / "inbox").mkdir()

    tm = {
        "members": [
            {
                "memberId": "ag-chenzhengqi",
                "displayName": "陈正齐",
                "openclawAgentId": "chenzhengqi",
            }
        ]
    }
    (vc / "data" / "team-members.json").write_text(json.dumps(tm), encoding="utf-8")

    cfg = {
        "routes": {
            "ag-chenzhengqi": {"kind": "openclaw_agent", "openclawAgentId": "chenzhengqi"},
            "ag-llama-agent": {"kind": "openclaw_agent", "openclawAgentId": "chenzhengqi"},
        }
    }
    (vc / "data" / "president-channel-config.json").write_text(
        json.dumps(cfg), encoding="utf-8"
    )
    (vc / "data" / ".m0-runtime-bootstrapped").write_text("1\n", encoding="utf-8")

    monkeypatch.setenv("VCOMPANY_ROOT", str(vc))
    sys.path.insert(0, str(VC_ROOT / "scripts"))

    import vcompany_paths
    import ag_readiness_lib

    monkeypatch.setattr(vcompany_paths, "VC", vc)
    monkeypatch.setattr(ag_readiness_lib, "VC", vc)

    for mod_name in (
        "ag_dispatch",
        "dispatch_inbox_lib",
        "wo_dag_tick_lib",
        "vp_console_status_lib",
        "trigger_loop_suppress_lib",
    ):
        try:
            mod = __import__(mod_name)
            monkeypatch.setattr(mod, "VC", vc)
        except ImportError:
            pass

    try:
        import ag_dispatch

        monkeypatch.setattr(
            ag_dispatch,
            "CFG",
            vc / "data" / "president-channel-config.json",
        )
    except ImportError:
        pass

    return vc
