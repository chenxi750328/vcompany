#!/usr/bin/env python3
"""总裁台 harvest 机械门禁 — 投递/收割链路的单元级验证（不依赖 live AG）。"""
from __future__ import annotations

import json
from pathlib import Path

VC = Path("/home/cx/vcompany")

FIXTURES = (
    {
        "id": "cli_stdout_nested_q11",
        "path": VC / "data/.president-cli-president-chat-order-20260626-090301.stdout.json",
        "must_contain": ("Q1 ·", "Q11 ·"),
        "must_not_contain": ('"runId"', '"injectedWorkspaceFiles"'),
    },
    {
        "id": "cli_stdout_nested_followup",
        "path": VC / "data/.president-cli-president-chat-order-20260626-091643.stdout.json",
        "must_contain": ("RAG", "质量目标"),
        "must_not_contain": ("Q1 · 你是谁", '"runId"'),
    },
)

INTERVIEW_OPENCLAW_AGENTS = ("cursor-agent", "chenfangxian", "chenfangduan")


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _check_parse_fixtures() -> dict:
    import sys

    if str(VC / "scripts") not in sys.path:
        sys.path.insert(0, str(VC / "scripts"))
    from scheduler_lib import openclaw_cli_response_complete, parse_openclaw_cli_response  # noqa: E402

    failures: list[str] = []
    for fx in FIXTURES:
        path = fx["path"]
        if not path.is_file():
            failures.append(f"{fx['id']}: missing fixture {path.relative_to(VC)}")
            continue
        raw = path.read_text(encoding="utf-8")
        if not openclaw_cli_response_complete(raw):
            failures.append(f"{fx['id']}: stdout not marked complete")
        parsed = parse_openclaw_cli_response(raw)
        if not parsed.strip():
            failures.append(f"{fx['id']}: parse returned empty")
        if parsed.lstrip().startswith("{"):
            failures.append(f"{fx['id']}: parse leaked raw JSON")
        for needle in fx.get("must_contain") or ():
            if needle not in parsed:
                failures.append(f"{fx['id']}: missing {needle!r}")
        for bad in fx.get("must_not_contain") or ():
            if bad in parsed:
                failures.append(f"{fx['id']}: must not contain {bad!r}")
    return {
        "ok": not failures,
        "failures": failures,
        "fixtures": len(FIXTURES),
    }


def _check_session_integrity() -> dict:
    import sys

    if str(VC / "scripts") not in sys.path:
        sys.path.insert(0, str(VC / "scripts"))
    from openclaw_session_lib import check_agent_main_session  # noqa: E402

    bad: list[str] = []
    for agent_id in INTERVIEW_OPENCLAW_AGENTS:
        row = check_agent_main_session(agent_id)
        if not row.get("ok"):
            bad.append(f"{agent_id}:{row.get('reason')}")
    return {"ok": not bad, "failedAgents": bad, "checked": list(INTERVIEW_OPENCLAW_AGENTS)}


def _check_cli_harvest_discipline() -> dict:
    """静态约束：CLI 异步 harvest 不得 session 回填；必须有 baseline 打点。"""
    import sys

    if str(VC / "scripts") not in sys.path:
        sys.path.insert(0, str(VC / "scripts"))
    import president_console_lib as pcl  # noqa: E402

    src = Path(pcl.__file__).read_text(encoding="utf-8")
    failures: list[str] = []
    if "def _is_cli_async_row" not in src:
        failures.append("missing _is_cli_async_row")
    if "_stamp_pending_baseline_reply" not in src:
        failures.append("missing _stamp_pending_baseline_reply")
    if 'elif result.get("mode") == "openclaw_agent_cli_async"' not in src:
        failures.append("CLI async dispatch does not stamp baseline")
    poll_chunk = src.split("def poll_president_openclaw_pending", 1)[-1].split("def list_events", 1)[0]
    if "cli_async = _is_cli_async_row(row)" not in poll_chunk:
        failures.append("poll missing cli_async guard")
    if "raw[:8000]" in poll_chunk:
        failures.append("poll still has raw[:8000] fallback")
    return {"ok": not failures, "failures": failures}


def _check_stale_harvest_simulation() -> dict:
    """模拟：baseline 与 reply 相同 → 不得判 harvest ready（Gateway 路径）。"""
    import sys

    if str(VC / "scripts") not in sys.path:
        sys.path.insert(0, str(VC / "scripts"))
    from president_console_lib import _gateway_harvest_ready  # noqa: E402

    same = "旧十一问完整答复" * 40
    row = {
        "promptChars": 400,
        "baselineReply": same,
        "harvestReply": same,
        "harvestReplySince": "2026-06-26T09:00:00+08:00",
        "ts": "2026-06-26T09:00:00+08:00",
    }
    ready = _gateway_harvest_ready(row, same, elapsed=30.0)
    return {
        "ok": ready is False,
        "detail": "baseline==reply must not harvest",
        "ready": ready,
    }


def run_president_harvest_verify() -> dict:
    parse_fx = _check_parse_fixtures()
    session = _check_session_integrity()
    discipline = _check_cli_harvest_discipline()
    stale = _check_stale_harvest_simulation()
    sub = {
        "parse_fixtures": parse_fx,
        "session_integrity": session,
        "cli_harvest_discipline": discipline,
        "stale_harvest_simulation": stale,
    }
    failures = [k for k, v in sub.items() if not v.get("ok")]
    all_fail_msgs: list[str] = []
    for k, v in sub.items():
        for f in v.get("failures") or []:
            all_fail_msgs.append(f"{k}:{f}")
        if not v.get("ok") and not v.get("failures"):
            all_fail_msgs.append(f"{k}:{v.get('detail') or 'fail'}")
    return {
        "id": "president_harvest_verify",
        "ok": not failures,
        "severity": "P0" if failures else "OK",
        "detail": sub,
        "failures": all_fail_msgs,
        "hint": "总裁口试/投递前须 PASS；python3 scripts/president-harvest-verify.py --gate",
    }
