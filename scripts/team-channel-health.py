#!/usr/bin/env python3
"""团队通道健康 — CLI/路由器/桥积压/AG roster；陈方思巡检与 flow 测试前应 PASS。

用法: python3 scripts/team-channel-health.py [--json] [--fail-fast]
写入: data/team-channel-health.json
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
OUT = VC / "data" / "team-channel-health.json"
AGENT = Path(os.environ.get("CURSOR_AGENT_BIN", "/home/cx/.local/bin/agent"))
_SCRIPTS = VC / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from operational_health_lib import build_ag_roster_health_check  # noqa: E402


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def check_cursor_cli() -> dict:
    if not AGENT.is_file():
        return {"id": "cursor_cli", "ok": False, "severity": "P0", "detail": f"missing {AGENT}"}
    try:
        p = subprocess.run(
            [str(AGENT), "-p", "--trust", "--output-format", "text", "--model", "grok-4.3", "reply OK only"],
            cwd=str(VC),
            capture_output=True,
            text=True,
            timeout=45,
        )
        out = (p.stdout or "").strip()
        ok = p.returncode == 0 and out.upper().startswith("OK")
        return {
            "id": "cursor_cli",
            "ok": ok,
            "severity": "P0" if not ok else "OK",
            "detail": out[:120] if ok else ((p.stderr or p.stdout or "")[:200]),
        }
    except subprocess.TimeoutExpired:
        return {"id": "cursor_cli", "ok": False, "severity": "P1", "detail": "timeout 45s"}
    except OSError as e:
        return {"id": "cursor_cli", "ok": False, "severity": "P0", "detail": str(e)}


def check_bridge_router() -> dict:
    try:
        r = subprocess.run(["pgrep", "-f", "python3.*vp-bridge-router"], capture_output=True, text=True)
        pids = [x for x in (r.stdout or "").split() if x.strip()]
        ok = bool(pids)
        return {
            "id": "bridge_router",
            "ok": ok,
            "severity": "P0" if not ok else "OK",
            "detail": f"pids={pids}" if ok else "vp-bridge-router not running",
        }
    except OSError as e:
        return {"id": "bridge_router", "ok": False, "severity": "P0", "detail": str(e)}


def _count_processing() -> dict:
    rows = {}
    for name in ("chenfangsi", "chenfangzhu", "chenfangwu"):
        proc = VC / "data" / name / "processing"
        n = len(list(proc.glob("*.json"))) if proc.is_dir() else 0
        rows[name] = n
    return rows


def check_bridge_backlog() -> dict:
    counts = _count_processing()
    total = sum(counts.values())
    ok = total < 5
    return {
        "id": "bridge_backlog",
        "ok": ok,
        "severity": "P1" if not ok else "OK",
        "detail": counts,
        "hint": "processing 积压过多：IDE 未消费哨兵或 outbox 未写",
    }


def check_dashboard() -> dict:
    try:
        import urllib.request

        with urllib.request.urlopen("http://127.0.0.1:18766/api/health", timeout=5) as r:
            ok = r.status == 200
        return {"id": "dashboard", "ok": ok, "severity": "P1" if not ok else "OK", "detail": "18766 up"}
    except Exception as e:
        return {"id": "dashboard", "ok": False, "severity": "P1", "detail": str(e)}


def run_all() -> dict:
    checks = [
        check_cursor_cli(),
        check_bridge_router(),
        check_bridge_backlog(),
        check_dashboard(),
        build_ag_roster_health_check(),
    ]
    failed = [c for c in checks if not c.get("ok")]
    p0 = [c for c in failed if c.get("severity") == "P0"]
    return {
        "ts": _now(),
        "ok": len(failed) == 0,
        "readyForFlow": len(p0) == 0,
        "checks": checks,
        "failed": [c["id"] for c in failed],
        "p0": [c["id"] for c in p0],
    }


def main(argv: list[str]) -> int:
    report = run_all()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if "--json" in argv:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if report["ok"] else "FAIL"
        print(f"[team-channel-health] {status} failed={report['failed']}")
        for c in report["checks"]:
            mark = "OK" if c["ok"] else "FAIL"
            print(f"  [{mark}] {c['id']}: {c.get('detail')}")
    if "--fail-fast" in argv and not report["ok"]:
        return 1
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
