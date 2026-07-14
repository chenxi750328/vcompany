#!/usr/bin/env python3
"""检测/阻挡 VP 会话对陈克劳审计 outbox 的越权写入。

用法:
  python3 scripts/chenkelao-audit-outbox-guard.py --gate
  # 工作树若有新增/修改 data/chenkelao/outbox/AUDIT-VERDICT* 且无真身戳 → exit 1

真身戳：outbox JSON 含 "auditorSession":"ag-chenkelao-cursor" 且不含
  invalidReason / forged 标记。VP 假扮产物应 verdict=INVALID。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from vcompany_paths import VC

OUTBOX = VC / "data/chenkelao/outbox"
PAT = "AUDIT-VERDICT"


def _git_changed() -> list[Path]:
    r = subprocess.run(
        ["git", "status", "--porcelain", "-u", "data/chenkelao/outbox/"],
        cwd=VC,
        capture_output=True,
        text=True,
    )
    paths: list[Path] = []
    for line in (r.stdout or "").splitlines():
        if PAT not in line:
            continue
        # XY path
        parts = line[3:].strip().split(" -> ")
        rel = parts[-1].strip().strip('"')
        paths.append(VC / rel)
    return paths


def check() -> dict:
    issues: list[str] = []
    for p in _git_changed():
        if not p.is_file():
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            issues.append(f"{p.relative_to(VC)}: unreadable ({e})")
            continue
        if d.get("verdict") == "INVALID" or d.get("invalidReason"):
            continue  # 自纠作废件允许
        stamp = d.get("auditorSession") or d.get("processedVia") or ""
        # VP-forged heuristic: missing auditorSession AND recent VP path
        if d.get("auditor") == "ag-chenkelao" and "ag-chenkelao-cursor" not in str(stamp):
            # still allow historical real audits that used inbox→outbox wording
            if "假扮" in str(d) or "generalPurpose" in str(d):
                issues.append(f"{p.relative_to(VC)}: forged markers")
            # require explicit true-body stamp for NEW files (untracked)
            st = subprocess.run(
                ["git", "ls-files", "--error-unmatch", str(p.relative_to(VC))],
                cwd=VC,
                capture_output=True,
            )
            if st.returncode != 0 and not d.get("auditorSession"):
                issues.append(
                    f"{p.relative_to(VC)}: NEW AUDIT-VERDICT without auditorSession=ag-chenkelao-cursor "
                    f"(VP must not write chenkelao outbox; inbox only)"
                )
    return {
        "ok": not issues,
        "issues": issues,
        "ruling": (
            "PASS"
            if not issues
            else "FAIL: VP must not forge 陈克劳 AUDIT-VERDICT outbox"
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args()
    report = check()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.gate and not report["ok"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
