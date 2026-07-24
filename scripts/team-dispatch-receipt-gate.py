#!/usr/bin/env python3
"""B06 AG团队管理 · 域 gate：roster/team-admin 读侧与 team-channel-health 一致 + 真实派发回执。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from vcompany_paths import vcompany_root  # noqa: E402

HEALTH_PROBE_MARKERS = (
    "team-channel-health",
    "channel_health",
    "health_probe",
    "health-probe",
    "health_snapshot",
)


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _health_check(health: dict, check_id: str) -> dict:
    for c in health.get("checks") or []:
        if c.get("id") == check_id:
            return c
    return {}


def bridge_folder_keys(issue_cfg: dict) -> set[str]:
    out: set[str] = set()
    for rel in (issue_cfg.get("bridge_members") or {}).values():
        out.add(Path(str(rel)).name)
    return out


def check_read_side_consistency(
    team: dict,
    health: dict,
    issue_cfg: dict,
) -> tuple[bool, list[str], dict]:
    """team-admin 读 team-members；health bridge_backlog 用 bridge 目录名作键。"""
    issues: list[str] = []
    bridge_members = issue_cfg.get("bridge_members") or {}
    backlog = _health_check(health, "bridge_backlog")
    detail = backlog.get("detail") or {}
    if not isinstance(detail, dict):
        detail = {}

    members_by_id = {m.get("memberId"): m for m in team.get("members") or [] if m.get("memberId")}
    expected_keys = bridge_folder_keys(issue_cfg)
    registry_gaps: list[str] = []

    for mid, rel in bridge_members.items():
        folder = Path(str(rel)).name
        member = members_by_id.get(mid)
        if not member:
            registry_gaps.append(f"{mid}->{folder}")
            continue
        if member.get("status", "active") != "active":
            issues.append(f"bridge member {mid} not active in team-members.json")

    for key in expected_keys:
        if key not in detail:
            issues.append(
                f"team-channel-health bridge_backlog missing folder key {key} (team-admin bridge read)"
            )

    extra_keys = set(detail.keys()) - expected_keys
    if extra_keys:
        issues.append(f"team-channel-health bridge_backlog has unknown keys: {sorted(extra_keys)}")

    for mid, rel in bridge_members.items():
        member = members_by_id.get(mid)
        if not member or member.get("status", "active") != "active":
            continue
        folder = Path(str(rel)).name
        if folder not in detail:
            issues.append(
                f"roster member {mid} maps to {folder} but team-channel-health bridge_backlog lacks it"
            )

    meta = {
        "activeBridgeMembers": len(bridge_members),
        "bridgeBacklogKeys": sorted(detail.keys()),
        "expectedBridgeKeys": sorted(expected_keys),
        "teamMemberCount": len(team.get("members") or []),
        "registryGaps": registry_gaps,
    }
    return len(issues) == 0, issues, meta


def _is_health_probe_receipt(payload: dict, path: Path) -> bool:
    blob = " ".join(
        str(payload.get(k) or "")
        for k in ("woId", "taskId", "summary", "source", "route")
    ).lower()
    blob += " " + path.name.lower()
    if any(m in blob for m in HEALTH_PROBE_MARKERS):
        return True
    wo_id = str(payload.get("woId") or "").upper()
    if "HEALTH" in wo_id and "DISPATCH" not in wo_id:
        return True
    if wo_id.startswith("PROBE-"):
        return True
    return False


def _receipt_is_successful(payload: dict) -> bool:
    receipt = payload.get("complianceReceipt") or {}
    if receipt.get("gateResult") == "PASS":
        return True
    for v in payload.get("verify") or []:
        if v.get("exitCode") == 0:
            return True
    if payload.get("ok") is True and payload.get("woId"):
        return True
    return False


def find_dispatch_receipts(vc: Path) -> list[dict]:
    """扫描 member outbox/done：至少一条真实 WO 派发成功回执（非健康探针）。"""
    rows: list[dict] = []
    data_root = vc / "data"
    if not data_root.is_dir():
        return rows

    for sub in sorted(data_root.iterdir()):
        if not sub.is_dir():
            continue
        for subdir in ("outbox", "done"):
            folder = sub / subdir
            if not folder.is_dir():
                continue
            for fp in sorted(folder.glob("*.json")):
                payload = _load_json(fp)
                if not payload.get("woId"):
                    continue
                if _is_health_probe_receipt(payload, fp):
                    continue
                if not _receipt_is_successful(payload):
                    continue
                try:
                    rel = str(fp.relative_to(vc))
                except ValueError:
                    rel = str(fp)
                rows.append(
                    {
                        "path": rel,
                        "woId": payload.get("woId"),
                        "taskId": payload.get("taskId"),
                        "memberId": payload.get("memberId") or sub.name,
                        "gateResult": (payload.get("complianceReceipt") or {}).get("gateResult"),
                        "route": payload.get("route"),
                    }
                )
    return rows


def load_team_admin_view(vc: Path) -> dict:
    """team-admin /api/team 读侧：team-members.json（与 vcompany_team_lib.load_team 同真源）。"""
    team_path = vc / "data" / "team-members.json"
    if not team_path.is_file():
        return {"members": [], "version": 1}
    payload = _load_json(team_path)
    if not payload.get("members"):
        return {"members": [], "version": payload.get("version", 1)}
    return payload


def run_gate(vc: Path | None = None) -> dict:
    root = (vc or vcompany_root()).resolve()
    team = load_team_admin_view(root)
    health = _load_json(root / "data" / "team-channel-health.json")
    issue_cfg = _load_json(root / "data" / "issue-dispatch-config.json")

    read_ok, read_issues, read_meta = check_read_side_consistency(team, health, issue_cfg)
    receipts = find_dispatch_receipts(root)
    dispatch_ok = len(receipts) >= 1

    issues = list(read_issues)
    if not dispatch_ok:
        issues.append("no real dispatch success receipt found (need >=1 non-health-probe outbox)")

    ok = read_ok and dispatch_ok
    return {
        "ok": ok,
        "ecId": "B06-EC-BA-TEAM-01",
        "checks": {
            "readSideConsistency": {"ok": read_ok, "issues": read_issues, "meta": read_meta},
            "dispatchReceipt": {
                "ok": dispatch_ok,
                "count": len(receipts),
                "sample": receipts[:3],
            },
        },
        "issues": issues,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="B06 team dispatch receipt domain gate")
    ap.add_argument("--gate", action="store_true", help="run domain gate (exit 0/1)")
    ap.add_argument("--json", action="store_true", help="JSON output")
    ap.add_argument("--vc-root", default="", help="override vcompany root (tests)")
    args = ap.parse_args()

    vc = Path(args.vc_root).resolve() if args.vc_root else None
    result = run_gate(vc)

    if args.json or args.gate:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif result["ok"]:
        print("OK team-dispatch-receipt-gate")
    else:
        print("FAIL team-dispatch-receipt-gate")
        for issue in result.get("issues") or []:
            print(" ", issue)

    if args.gate:
        return 0 if result["ok"] else 1
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
