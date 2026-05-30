#!/usr/bin/env python3
"""VP T3 签字门禁：benchmarkVersion 一致；CCB 后须有 ccbRef（若标记 reverify）。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
ROSTER = VC / "dashboard" / "tb-001-roster.json"
BENCH = VC / "data" / "tb-001-benchmark.json"


def main() -> int:
    p = argparse.ArgumentParser(description="Gate VP T3 sign-off on roster rows")
    p.add_argument("--agent-id", help="check one agent")
    p.add_argument(
        "--pre-sign",
        action="store_true",
        help="VP 即将签 T3：拒签缺 version / 漂移尺（不要求已有 vpT3At）",
    )
    p.add_argument("--json", action="store_true")
    args = p.parse_args()

    _SCRIPTS = Path(__file__).resolve().parent
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    from spawn_roster_gate import check_t3_post_sign, check_t3_pre_sign  # noqa: WPS433

    if args.pre_sign and args.agent_id:
        ok, issues = check_t3_pre_sign(args.agent_id)
    elif args.agent_id:
        ok, issues = check_t3_post_sign()
        issues = [i for i in issues if args.agent_id in i]
        ok = len(issues) == 0
    else:
        ok, issues = check_t3_post_sign()

    roster = json.loads(ROSTER.read_text(encoding="utf-8")) if ROSTER.is_file() else {}
    bench = json.loads(BENCH.read_text(encoding="utf-8")) if BENCH.is_file() else {}
    top_ver = roster.get("benchmarkVersion") or bench.get("benchmarkVersion")
    out = {"ok": ok, "benchmarkVersion": top_ver, "issues": issues}
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("OK" if ok else "FAIL")
        for i in issues:
            print(" ", i)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
