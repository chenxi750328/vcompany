#!/usr/bin/env python3
"""benchmark 尺锚门禁：benchmarkVersion 一致 + 输出/校验文件 sha256。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

# 相对仓根解析；可用环境变量 VC_COMPANY_ROOT 覆盖（TSK-DEL-1165 场景3）
VC = Path(os.environ.get("VC_COMPANY_ROOT") or Path(__file__).resolve().parents[1])
BENCH = VC / "data" / "tb-001-benchmark.json"
ROSTER = VC / "dashboard" / "tb-001-roster.json"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    p = argparse.ArgumentParser(description="Gate benchmark file version + sha256")
    p.add_argument("--expect-sha256", help="compare to computed file hash")
    p.add_argument("--json", action="store_true")
    args = p.parse_args()

    issues: list[str] = []
    if not BENCH.is_file():
        issues.append(f"missing {BENCH}")
        print(json.dumps({"ok": False, "issues": issues}, ensure_ascii=False))
        return 1

    bench = json.loads(BENCH.read_text(encoding="utf-8"))
    bench_ver = bench.get("benchmarkVersion")
    digest = file_sha256(BENCH)

    roster_ver = None
    roster_hash = None
    if ROSTER.is_file():
        roster = json.loads(ROSTER.read_text(encoding="utf-8"))
        roster_ver = roster.get("benchmarkVersion")
        roster_hash = roster.get("benchmarkFileSha256")

    if roster_ver and bench_ver and roster_ver != bench_ver:
        issues.append(f"roster.benchmarkVersion({roster_ver}) != benchmark({bench_ver})")
    if roster_ver and not bench_ver:
        issues.append("benchmark.json missing benchmarkVersion")
    if roster_hash and roster_hash != digest:
        issues.append("roster.benchmarkFileSha256 != current file sha256")

    if args.expect_sha256 and args.expect_sha256 != digest:
        issues.append(f"expect-sha256 mismatch (got {digest[:16]}…)")

    ok = len(issues) == 0
    out = {
        "ok": ok,
        "benchmarkVersion": bench_ver,
        "rosterBenchmarkVersion": roster_ver,
        "benchmarkFileSha256": digest,
        "issues": issues,
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("OK" if ok else "FAIL")
        print(f"  benchmarkVersion={bench_ver}")
        print(f"  benchmarkFileSha256={digest}")
        for i in issues:
            print(" ", i)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
