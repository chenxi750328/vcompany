#!/usr/bin/env python3
"""团建 spawn / VP T3 签字 · roster 尺锚机械门禁（benchmarkVersion）。"""
from __future__ import annotations

import json
from pathlib import Path

VC = Path("/home/cx/vcompany")
ROSTER = VC / "dashboard" / "tb-001-roster.json"
BENCH = VC / "data" / "tb-001-benchmark.json"


def _load(path: Path) -> dict:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def find_roster_agent(roster: dict, agent_id: str) -> dict | None:
    for a in roster.get("agents", []):
        if a.get("agentId") == agent_id:
            return a
    return None


def roster_version_context() -> tuple[str | None, str | None, list[str]]:
    """返回 (roster_top, benchmark_file, issues)。"""
    roster = _load(ROSTER)
    bench = _load(BENCH)
    issues: list[str] = []
    top = roster.get("benchmarkVersion") or bench.get("benchmarkVersion")
    bench_ver = bench.get("benchmarkVersion")
    if not top:
        issues.append("roster 顶栏缺少 benchmarkVersion")
    if not bench_ver:
        issues.append("tb-001-benchmark.json 缺少 benchmarkVersion")
    if top and bench_ver and top != bench_ver:
        issues.append(f"roster({top}) != benchmark({bench_ver})")
    return top, bench_ver, issues


def check_spawn_roster(agent_id: str) -> tuple[bool, list[str]]:
    """PO spawn 前：行级 version 须与顶栏/benchmark 一致。"""
    issues = list(roster_version_context()[2])
    roster = _load(ROSTER)
    row = find_roster_agent(roster, agent_id)
    if not row:
        issues.append(f"{agent_id}: 不在 tb-001-roster")
        return False, issues
    top = roster.get("benchmarkVersion")
    row_ver = row.get("benchmarkVersion") or top
    if not row_ver:
        issues.append(f"{agent_id}: spawn 前缺少 benchmarkVersion（行或顶栏）")
    elif top and row_ver != top:
        issues.append(f"{agent_id}: 行 version({row_ver}) != 顶栏({top})")
    if row.get("t3Status") == "pending_reverify" and not row.get("ccbRef"):
        issues.append(f"{agent_id}: pending_reverify 且无 ccbRef，禁止 spawn")
    return len(issues) == 0, issues


def check_t3_pre_sign(agent_id: str) -> tuple[bool, list[str]]:
    """VP 写 vpT3At 前：必须可绑定当前尺。"""
    ok_spawn, issues = check_spawn_roster(agent_id)
    if not ok_spawn:
        return False, [f"T3拒签: {i}" for i in issues]
    roster = _load(ROSTER)
    row = find_roster_agent(roster, agent_id) or {}
    top = roster.get("benchmarkVersion")
    if row.get("vpT3At") or row.get("vpT3Ref"):
        row_ver = row.get("benchmarkVersion") or top
        if not row_ver:
            issues = [f"{agent_id}: 已 T3 但缺 benchmarkVersion"]
            return False, issues
    return True, []


def check_t3_post_sign() -> tuple[bool, list[str]]:
    """全表已签 T3 行审计（roster-t3-gate 同款）。"""
    roster = _load(ROSTER)
    bench = _load(BENCH)
    top = roster.get("benchmarkVersion") or bench.get("benchmarkVersion")
    issues: list[str] = list(roster_version_context()[2])
    for a in roster.get("agents", []):
        aid = a.get("agentId", "?")
        if not a.get("vpT3At") and not a.get("vpT3Ref"):
            continue
        row_ver = a.get("benchmarkVersion") or top
        if not row_ver:
            issues.append(f"{aid}: T3 signed but missing benchmarkVersion")
        elif top and row_ver != top:
            issues.append(f"{aid}: row version {row_ver} != roster top {top}")
        if a.get("t3Status") == "pending_reverify" and not a.get("ccbRef"):
            issues.append(f"{aid}: pending_reverify without ccbRef")
    return len(issues) == 0, issues
