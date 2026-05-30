#!/usr/bin/env python3
"""TB-001 单 AG benchmark 自动检查（辅助 Q 维度）"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VC = ROOT
BENCH = VC / "data/tb-001-benchmark.json"
ROSTER = VC / "dashboard/tb-001-roster.json"


def load_bench(agent_id: str) -> dict | None:
    data = json.loads(BENCH.read_text(encoding="utf-8"))
    for b in data["benchmarks"]:
        if b["agentId"] == agent_id:
            return b
    return None


def check_mkt_01(acc: dict) -> tuple[bool, str]:
    p = VC / acc.get("outPath", "docs/01-market/tb-001-insight.md")
    if not p.is_file():
        return False, f"缺少 {p}"
    text = p.read_text(encoding="utf-8", errors="replace")
    urls = re.findall(r"https?://\S+", text)
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    ok = len(urls) >= acc.get("minItems", 3) and len(lines) >= acc.get("minItems", 3)
    return ok, f"urls={len(urls)} lines={len(lines)}"


def check_eng_01(_acc: dict) -> tuple[bool, str]:
    r = subprocess.run(
        ["git", "-C", str(VC), "diff", "--name-only"],
        capture_output=True,
        text=True,
    )
    files = [f for f in r.stdout.splitlines() if f.strip()]
    ok = len(files) >= 1
    return ok, f"diff_files={len(files)}"


def check_ops_01(_acc: dict) -> tuple[bool, str]:
    return True, "manual:确认Shell-only且无Sonnet日志"


def check_ops_02(_acc: dict) -> tuple[bool, str]:
    script = VC / "scripts/org-health.sh"
    if not script.is_file():
        return False, "无 org-health.sh"
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=120)
    ok = r.returncode == 0 and len(r.stdout.strip()) > 20
    return ok, f"exit={r.returncode} len={len(r.stdout)}"


def check_gov_01(_acc: dict) -> tuple[bool, str]:
    if ROSTER.is_file():
        r = json.loads(ROSTER.read_text(encoding="utf-8"))
        if r.get("agents"):
            return True, "roster存在"
    return False, "roster未就绪"


CHECKERS = {
    "mkt-01": check_mkt_01,
    "eng-01": check_eng_01,
    "ops-01": check_ops_01,
    "ops-02": check_ops_02,
    "gov-01": check_gov_01,
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", required=True)
    args = ap.parse_args()
    b = load_bench(args.agent)
    if not b:
        print(f"未知 agent: {args.agent}", file=sys.stderr)
        return 1
    kind = b.get("autoCheck", "manual")
    if kind == "manual":
        print(f"{args.agent} {b['benchmarkId']}: manual-only")
        return 0
    fn = CHECKERS.get(kind)
    if not fn:
        print(f"无 checker: {kind}")
        return 0
    ok, msg = fn(b.get("acceptance", {}))
    print(f"{args.agent} {b['benchmarkId']}: {'PASS' if ok else 'FAIL'} — {msg}")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
