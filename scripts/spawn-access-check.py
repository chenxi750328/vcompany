#!/usr/bin/env python3
"""PO spawn 前通道/登录自检 — 黄区失败记 E4，不 escalate 总裁登录。"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

VC = Path("/home/cx/vcompany")
CATALOG = VC / "data" / "ag-access-catalog.json"
ROSTER = VC / "dashboard" / "tb-001-roster.json"
GATEWAY = "http://127.0.0.1:18789"


def load_catalog() -> dict:
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def channels_for_agent(catalog: dict, agent_id: str) -> list[dict]:
    out = []
    for ch in catalog.get("channels", []):
        agents = ch.get("usedByAgents") or []
        if agent_id in agents or "all_spawn" in agents or "po_spawn_path" in agents:
            out.append(ch)
    return out


def roster_spawn_gate(agent_id: str) -> list[str]:
    if str(VC / "scripts") not in sys.path:
        sys.path.insert(0, str(VC / "scripts"))
    from spawn_roster_gate import check_spawn_roster  # noqa: WPS433

    ok, issues = check_spawn_roster(agent_id)
    return [] if ok else issues


def gateway_up() -> bool:
    try:
        req = urllib.request.Request(f"{GATEWAY}/health", method="GET")
        with urllib.request.urlopen(req, timeout=3) as resp:
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def main() -> int:
    p = argparse.ArgumentParser(description="Pre-spawn access check (IDE/CLI/Web/API KEY)")
    p.add_argument("--agent-id", required=True, help="OpenClaw agentId to spawn")
    p.add_argument("--skip-gateway", action="store_true")
    p.add_argument("--skip-roster", action="store_true", help="跳过 benchmarkVersion 尺锚（仅调试）")
    p.add_argument("--json", action="store_true")
    args = p.parse_args()

    if not CATALOG.is_file():
        print("FAIL: missing ag-access-catalog.json", file=sys.stderr)
        return 2

    catalog = load_catalog()
    channels = channels_for_agent(catalog, args.agent_id)
    gw_ok = gateway_up() if not args.skip_gateway else True

    issues: list[str] = []
    yellow: list[str] = []
    for ch in channels:
        level = ch.get("automation", "yellow")
        label = ch.get("label", ch.get("id"))
        if level in ("yellow", "red"):
            yellow.append(f"{label} ({level})")
        if ch.get("id") == "openclaw-gateway" and not gw_ok:
            issues.append("gateway_down")

    if not channels:
        yellow.append(f"agentId={args.agent_id} 未登记在 ag-access-catalog（请 VP 补登记）")

    roster_issues: list[str] = []
    if not args.skip_roster:
        roster_issues = roster_spawn_gate(args.agent_id)
        issues.extend(roster_issues)

    result = {
        "agentId": args.agent_id,
        "gatewayUp": gw_ok,
        "channels": [c.get("id") for c in channels],
        "yellowZones": yellow,
        "blockers": issues,
        "rosterGate": roster_issues,
        "policy": "黄区失败记 E4/skip；禁止 escalate 总裁登录；缺 benchmarkVersion 机械阻断 spawn",
        "spawnOk": len(issues) == 0,
    }

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"agent={args.agent_id} gateway={'up' if gw_ok else 'DOWN'}")
        if yellow:
            print("yellow:", "; ".join(yellow))
        if issues:
            print("BLOCK:", "; ".join(issues))
        print(result["policy"])

    if issues:
        return 1
    if yellow and not args.skip_gateway:
        return 0  # warn only
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
