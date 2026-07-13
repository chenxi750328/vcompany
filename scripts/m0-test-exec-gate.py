#!/usr/bin/env python3
"""M0 gov-console · live exec 层机械探针（18766 dashboard + president API）。

WO-TEST-PRESIDENT-CONSOLE-FULL-01 · PCFULL-TST-06 · GOV-EXEC-001

用法:
  python3 scripts/m0-test-exec-gate.py
  python3 scripts/m0-test-exec-gate.py --gate
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

VC = Path(__file__).resolve().parent.parent
DASHBOARD = "http://127.0.0.1:18766"


def _get_json(url: str, *, timeout: float = 8.0) -> tuple[bool, dict | None, str]:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return True, json.loads(body), f"status={resp.status}"
    except urllib.error.HTTPError as e:
        return False, None, f"HTTP {e.code}"
    except (OSError, json.JSONDecodeError, ValueError) as e:
        return False, None, str(e)[:160]


def _get_status(url: str, *, timeout: float = 8.0) -> tuple[bool, int | None, str]:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return True, resp.status, "ok"
    except urllib.error.HTTPError as e:
        return False, e.code, f"HTTP {e.code}"
    except OSError as e:
        return False, None, str(e)[:160]


def run_gate() -> dict:
    checks: list[dict] = []
    failures: list[str] = []

    ok_h, health, note_h = _get_json(f"{DASHBOARD}/api/health")
    checks.append({"id": "api_health", "ok": ok_h and bool(health and health.get("ok"))})
    if not ok_h or not health or not health.get("ok"):
        failures.append(f"/api/health: {note_h}")
    elif int(health.get("apiVersion") or 0) < 2:
        checks[-1]["ok"] = False
        failures.append(f"apiVersion<2: {health.get('apiVersion')}")

    ok_a, agents, note_a = _get_json(f"{DASHBOARD}/api/president/agents")
    agent_count = len((agents or {}).get("agents") or [])
    checks.append({"id": "api_president_agents", "ok": ok_a and agent_count >= 1, "count": agent_count})
    if not ok_a or agent_count < 1:
        failures.append(f"/api/president/agents: {note_a}")

    ok_t, todos, note_t = _get_json(f"{DASHBOARD}/api/president/todos")
    groups = (todos or {}).get("groups") or {}
    primary_len = len(groups.get("primary") or [])
    checks.append({"id": "api_president_todos", "ok": ok_t and "groups" in (todos or {}), "primary": primary_len})
    if not ok_t or "groups" not in (todos or {}):
        failures.append(f"/api/president/todos: {note_t}")

    ok_c, status_c, note_c = _get_status(f"{DASHBOARD}/dashboard/president-console.html")
    checks.append({"id": "president_console_html", "ok": ok_c and status_c == 200})
    if not ok_c or status_c != 200:
        failures.append(f"president-console.html: {note_c}")

    ok_r, status_r, note_r = _get_status(f"{DASHBOARD}/")
    checks.append({"id": "dashboard_root", "ok": ok_r and status_r == 200})
    if not ok_r:
        failures.append(f"dashboard root: {note_r}")

    return {
        "ok": not failures,
        "service": "vp-dashboard",
        "baseUrl": DASHBOARD,
        "checks": checks,
        "failures": failures,
        "sliceId": "ft-exec-03-president-ui",
        "evidence": "scripts/m0-test-exec-gate.py",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="M0 gov-console live exec gate")
    ap.add_argument("--gate", action="store_true", help="exit 1 when ok=false")
    args = ap.parse_args()
    report = run_gate()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.gate and not report.get("ok"):
        return 1
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
