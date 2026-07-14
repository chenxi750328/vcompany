#!/usr/bin/env python3
"""断点 A · L1 身份契约机械门禁（lib + 静态探针；全量接线见 --strict-wiring）。"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from ag_identity_lib import (  # noqa: E402
    SYNC_MARKER,
    VP_L1_REL,
    agent_by_member_id,
    identity_probe_prompt,
    validate_identity_probe_output,
)
from vcompany_paths import VC  # noqa: E402

# --gate 硬通过集（本 WO pathScope 内可稳定机验）
GATE_REQUIRED_IDS = frozenset(
    {
        "THREE-ON-DISK",
        "LIB-IMPORT",
        "QUAD-IDENTITY-PROBE",
        "SINGLE-CHAT-IDENTITY-PROBE",
        "PROBE-NO-ECHO",
        "PROBE-VALIDATOR",
    }
)


def _run(cmd: list[str]) -> tuple[int, str]:
    p = subprocess.run(cmd, cwd=VC, capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    return p.returncode, out.strip()


def _safe_read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def run_gate(*, strict_wiring: bool = False) -> dict:
    checks: list[dict] = []
    failures: list[str] = []
    warnings: list[str] = []

    def add(cid: str, ok: bool, note: str = "", *, tier: str = "gate") -> None:
        checks.append({"id": cid, "ok": ok, "tier": tier, "note": note})
        if not ok:
            msg = f"{cid}: {note}" if note else cid
            if tier == "gate":
                failures.append(msg)
            else:
                warnings.append(msg)

    three = [
        "ag_identity_lib.py",
        "ag-identity-runtime-gate.py",
        "president-single-chat-gate.py",
    ]
    missing = [n for n in three if not (VC / "scripts" / n).is_file()]
    add("THREE-ON-DISK", not missing, f"missing={missing}" if missing else "ok")

    try:
        from ag_identity_lib import l1_body_sha256_prefix  # noqa: E402

        add("LIB-IMPORT", True, "ag_identity_lib import ok")
    except Exception as e:  # noqa: BLE001
        add("LIB-IMPORT", False, str(e)[:200])

    quad = _safe_read(VC / "scripts/quad-sync-room-gate.py")
    add("QUAD-IDENTITY-PROBE", "identity_probe_prompt" in quad)

    single = _safe_read(VC / "scripts/president-single-chat-gate.py")
    add(
        "SINGLE-CHAT-IDENTITY-PROBE",
        "identity_probe_prompt" in single
        and ("president-single-chat-gate" + "-OK") not in single,
    )

    probe_member = "human-vp-cursor"
    probe = identity_probe_prompt(member_id=probe_member, task_id="probe-selftest")
    from ag_identity_lib import l1_body_sha256_prefix, probe_prompt_has_echoed_answers  # noqa: E402

    add(
        "PROBE-NO-ECHO",
        not probe_prompt_has_echoed_answers(probe, member_id=probe_member),
        "prompt must not leak expected field values",
    )

    l1_rel = VP_L1_REL
    sha = l1_body_sha256_prefix(l1_rel)
    sample = json.dumps(
        {
            "memberId": probe_member,
            "l1Path": l1_rel,
            "l1BodySha256Prefix": sha,
            "mode": "probe-readonly",
        },
        ensure_ascii=False,
    )
    ok, err = validate_identity_probe_output(
        sample,
        member_id=probe_member,
        l1_path=l1_rel,
    )
    add("PROBE-VALIDATOR", ok and bool(sha), err or ("missing L1 sha" if not sha else ""))

    # 全量接线（默认 warn，不计入 --gate report.ok）
    code, out = _run([sys.executable, "scripts/ag-sync-identity-from-l1.py"])
    try:
        sync = json.loads(out)
        sync_ok = sync.get("ok") is True and sync.get("failed", 1) == 0
    except json.JSONDecodeError:
        sync_ok = False
    add("SYNC-ALL", sync_ok, out[:200], tier="wiring")

    code, out = _run([sys.executable, "scripts/ag-roster-lint.py", "--scope", "l1", "--gate"])
    add("L1-LINT", code == 0, f"exit={code}", tier="wiring")

    hook = Path.home() / ".cursor/hooks/bridge-cursor-wake.py"
    hook_text = _safe_read(hook)
    add(
        "BRIDGE-L1-EMBED",
        "L1 身份" in hook_text and "read_text" in hook_text,
        hook.name,
        tier="wiring",
    )

    sched = _safe_read(VC / "scripts/scheduler_lib.py")
    add(
        "PROXY-SYSTEM-L1",
        bool(sched) and "build_l1_runtime_context" in sched and '"role": "system"' in sched,
        "missing scheduler_lib.py" if not sched else "",
        tier="wiring",
    )

    dispatch = _safe_read(VC / "scripts/ag_dispatch.py")
    add(
        "DISPATCH-L1-INJECT",
        bool(dispatch) and "build_l1_runtime_context" in dispatch,
        "missing ag_dispatch.py" if not dispatch else "",
        tier="wiring",
    )

    si = agent_by_member_id("ag-chenfangsi") or {}
    sub = VC / ".cursor/agents/chenfangsi.md"
    sub_ok = sub.is_file() and SYNC_MARKER in _safe_read(sub)
    add("SUBAGENT-SI-SYNC", sub_ok, str(sub.relative_to(VC)), tier="wiring")

    ws_si = VC / "vcompany-chenfangsi.code-workspace"
    ws_zhu = VC / "vcompany-chenfangzhu.code-workspace"
    add("WS-SI-EXISTS", ws_si.is_file(), str(ws_si.name), tier="wiring")
    add("WS-ZHU-EXISTS", ws_zhu.is_file(), str(ws_zhu.name), tier="wiring")

    gate_checks = [c for c in checks if c.get("tier") == "gate"]
    wiring_checks = [c for c in checks if c.get("tier") == "wiring"]
    gate_failures = [c["id"] for c in gate_checks if not c["ok"]]
    wiring_failures = [c["id"] for c in wiring_checks if not c["ok"]]

    if strict_wiring:
        failures.extend(f"{cid}: wiring" for cid in wiring_failures)

    return {
        "gate": "ag-identity-runtime-gate",
        "mode": "strict-wiring" if strict_wiring else "identity-contract",
        "ok": not failures,
        "failCount": len(failures),
        "passCount": len(checks) - len(failures),
        "gateRequired": sorted(GATE_REQUIRED_IDS),
        "checks": checks,
        "failures": failures,
        "warnings": warnings,
        "wiringFailCount": len(wiring_failures),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="L1 身份契约门禁（默认）/ 全量接线（--strict-wiring）")
    ap.add_argument("--gate", action="store_true", help="身份契约硬通过集须全绿")
    ap.add_argument(
        "--strict-wiring",
        action="store_true",
        help="接线检查也计入 report.ok（默认仅 warn）",
    )
    args = ap.parse_args()
    report = run_gate(strict_wiring=args.strict_wiring)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.gate and not report.get("ok"):
        return 1
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
