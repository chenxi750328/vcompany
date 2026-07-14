#!/usr/bin/env python3
"""M1–M7 落地验收门禁 — 总裁/VP 一条命令验证改进是否真落地。

  python3 scripts/reporter-confirm-governance-gate.py --gate
  python3 scripts/reporter-confirm-governance-gate.py --json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
VC = _SCRIPTS.parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

GATE_ID = "reporter-confirm-governance-gate"
MANIFEST = VC / "data" / "governance" / "reporter-confirm-measures-v1.json"


def _check_file(path: Path, needles: list[str], mid: str) -> dict:
    ok = path.is_file()
    missing = []
    if ok:
        text = path.read_text(encoding="utf-8")
        for n in needles:
            if n not in text:
                missing.append(n)
    return {
        "id": mid,
        "path": str(path.relative_to(VC)),
        "ok": ok and not missing,
        "missing": missing,
    }


def _run_probe(cmd: list[str], expect_fail: bool, mid: str) -> dict:
    env = {"REPORTER_CONFIRM_CALLER": "cursor-agent-session"}
    import os

    merged = {**os.environ, **env}
    r = subprocess.run(cmd, cwd=VC, env=merged, capture_output=True, text=True)
    ok = (r.returncode != 0) if expect_fail else (r.returncode == 0)
    return {
        "id": mid,
        "command": " ".join(cmd[-4:]),
        "expectFail": expect_fail,
        "exitCode": r.returncode,
        "ok": ok,
        "stderr": (r.stderr or r.stdout or "").strip()[:200],
    }


def run_checks() -> dict:
    checks: list[dict] = []
    checks.append(
        _check_file(
            VC / ".cursor/rules/reporter-confirm-no-proxy.mdc",
            ["cursor-agent-session", "禁止", "--evidence"],
            "M1",
        )
    )
    checks.append(
        _check_file(
            VC / "scripts/reporter-confirm.py",
            ["assert_caller_allowed", "--evidence", "load_and_validate_evidence"],
            "M2",
        )
    )
    checks.append(
        _check_file(
            VC / "scripts/reporter_confirm_lib.py",
            ["BLOCKED_CALLERS", "reporter-confirm-evidence-v1"],
            "M2-lib",
        )
    )
    checks.append(
        _check_file(
            VC / "scripts/review_lib.py",
            ["evidenceRef", "issue_done"],
            "M3",
        )
    )
    checks.append(
        _check_file(
            VC / "scripts/qa-review-open-gate.py",
            ["proxyClosureSuspect", "scan_proxy_closures"],
            "M4",
        )
    )
    checks.append(
        _check_file(
            VC / "scripts/reporter-confirm-rollback.py",
            ["reporter-confirm-rollback", "--apply"],
            "M5",
        )
    )
    checks.append(
        _check_file(
            VC / ".cursor/skills/vc-wo-run/SKILL.md",
            ["提出人确认", "cursor-agent-session"],
            "M6",
        )
    )
    checks.append(
        _check_file(
            VC / "data/chenzhenggu/qa-script-manifest.json",
            ["blockedCallers", "governanceGate"],
            "M7",
        )
    )
    checks.append(
        _run_probe(
            [
                "python3",
                "scripts/reporter-confirm.py",
                "issue",
                "--issue",
                "ISSUE-REVIEW-CLOSURE-20260703-001",
                "--by",
                "ag-chenkelao",
                "--note",
                "probe",
            ],
            expect_fail=True,
            mid="P1-no-evidence",
        )
    )
    checks.append(
        _run_probe(
            [
                "python3",
                "scripts/reporter-confirm.py",
                "issue",
                "--issue",
                "ISSUE-REVIEW-CLOSURE-20260703-001",
                "--by",
                "ag-chenkelao",
                "--evidence",
                "data/chenkelao/outbox/fake.json",
                "--note",
                "probe",
            ],
            expect_fail=True,
            mid="P2-blocked-caller",
        )
    )
    from reporter_confirm_lib import scan_proxy_closures

    suspects = scan_proxy_closures()
    checks.append(
        {
            "id": "P3-proxy-scan",
            "ok": isinstance(suspects, list),
            "proxyCount": len(suspects),
            "sample": suspects[:3],
        }
    )
    failed = [c for c in checks if not c.get("ok")]
    return {
        "gateId": GATE_ID,
        "ok": len(failed) == 0 and len(suspects) == 0,
        "measuresManifest": str(MANIFEST.relative_to(VC)) if MANIFEST.is_file() else None,
        "checks": checks,
        "failed": [c["id"] for c in failed],
        "proxyClosureSuspectCount": len(suspects),
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gate", action="store_true")
    p.add_argument("--json", action="store_true")
    args = p.parse_args()
    result = run_checks()
    if args.json or args.gate:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.gate:
        if result["ok"]:
            print(f"PASS {GATE_ID}: measures={len(result['checks'])} proxy=0")
            return 0
        print(f"FAIL {GATE_ID}: failed={result['failed']} proxy={result['proxyClosureSuspectCount']}", file=sys.stderr)
        return 1
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
