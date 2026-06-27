#!/usr/bin/env python3
"""试跑 WO-TEST-AGENT-RUNNER-01 — 模拟 Agent 与小脑交互（无需真实 Cursor 会话）。"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
TEST_DIR = VC / "data" / ".wo-test-agent-runner"


def run(cmd: list[str]) -> dict:
    p = subprocess.run(cmd, cwd=VC, capture_output=True, text=True)
    out = (p.stdout or "").strip()
    try:
        body = json.loads(out) if out else {}
    except json.JSONDecodeError:
        body = {"raw": out, "stderr": p.stderr}
    return {"exit": p.returncode, "body": body}


def step(title: str, cmd: list[str]) -> dict:
    print(f"\n=== {title} ===")
    r = run(cmd)
    print(json.dumps(r["body"], ensure_ascii=False, indent=2))
    return r


def main() -> int:
    if TEST_DIR.exists():
        shutil.rmtree(TEST_DIR)

    r = step("1 init", ["python3", "scripts/wo-agent-executor-init.py", "--wo", "WO-TEST-AGENT-RUNNER-01", "--reset"])
    if r["exit"] != 0:
        return 1

    r = step("2 tick (expect needs_wake)", ["python3", "scripts/wo-agent-executor-tick.py"])
    if not r["body"].get("needs_wake"):
        print("FAIL: expected needs_wake", file=sys.stderr)
        return 1

    r = step("3 agent in_progress", [
        "python3", "scripts/cursor-agent-run-status.py", "in_progress", "write_evidence", "正在写 evidence"
    ])
    r = step("4 tick (expect waitingAgent, no wake)", ["python3", "scripts/wo-agent-executor-tick.py"])
    if r["body"].get("needs_wake"):
        print("FAIL: should not wake while in_progress", file=sys.stderr)
        return 1

    TEST_DIR.mkdir(parents=True, exist_ok=True)
    (TEST_DIR / "evidence.txt").write_text("WO-TEST-AGENT-RUNNER-01-PASS\n", encoding="utf-8")

    r = step("5 agent done node1", ["python3", "scripts/cursor-agent-run-status.py", "done", "write_evidence"])
    r = step("6 tick (node1 pass, wake node2)", ["python3", "scripts/wo-agent-executor-tick.py"])
    if r["body"].get("currentNodeId") != "write_done_marker":
        print(f"FAIL: expected write_done_marker, got {r['body'].get('currentNodeId')}", file=sys.stderr)
        return 1

    r = step("7 agent in_progress node2", [
        "python3", "scripts/cursor-agent-run-status.py", "in_progress", "write_done_marker", "写 marker"
    ])
    (TEST_DIR / "done.marker").write_text("done\n", encoding="utf-8")
    r = step("8 agent done node2", ["python3", "scripts/cursor-agent-run-status.py", "done", "write_done_marker"])
    r = step("9 tick (completed)", ["python3", "scripts/wo-agent-executor-tick.py"])
    if not r["body"].get("completed"):
        print("FAIL: expected completed", file=sys.stderr)
        return 1

    # need_human path
    shutil.rmtree(TEST_DIR)
    step("10 reset for stall test", ["python3", "scripts/wo-agent-executor-init.py", "--wo", "WO-TEST-AGENT-RUNNER-01", "--reset"])
    step("11 need_human", [
        "python3", "scripts/cursor-agent-run-status.py", "need_human", "write_evidence", "模拟需总裁拍板"
    ])
    r = step("12 tick (stalled)", ["python3", "scripts/wo-agent-executor-tick.py"])
    if not r["body"].get("stalled"):
        print("FAIL: expected stalled", file=sys.stderr)
        return 1

    print("\n=== ALL PASS ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
