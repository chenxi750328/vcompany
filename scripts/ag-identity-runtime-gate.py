#!/usr/bin/env python3
"""断点 A · L1 运行时接线机械门禁（sync + lint + 静态探针契约）。"""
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
    agent_by_member_id,
    identity_probe_prompt,
    validate_identity_probe_output,
)
from vcompany_paths import VC  # noqa: E402


def _run(cmd: list[str]) -> tuple[int, str]:
    p = subprocess.run(cmd, cwd=VC, capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    return p.returncode, out.strip()


def run_gate() -> dict:
    checks: list[dict] = []
    failures: list[str] = []

    def add(cid: str, ok: bool, note: str = "") -> None:
        checks.append({"id": cid, "ok": ok, "note": note})
        if not ok:
            failures.append(f"{cid}: {note}")

    code, out = _run([sys.executable, "scripts/ag-sync-identity-from-l1.py"])
    try:
        sync = json.loads(out)
        add("SYNC-ALL", sync.get("ok") is True and sync.get("failed", 1) == 0, out[:200])
    except json.JSONDecodeError:
        add("SYNC-ALL", False, out[:200])

    code, out = _run([sys.executable, "scripts/ag-roster-lint.py", "--scope", "l1", "--gate"])
    add("L1-LINT", code == 0, f"exit={code}")

    hook = Path.home() / ".cursor/hooks/bridge-cursor-wake.py"
    hook_text = hook.read_text(encoding="utf-8") if hook.is_file() else ""
    add("BRIDGE-L1-EMBED", "L1 身份" in hook_text and "read_text" in hook_text, hook.name)

    sched = (VC / "scripts/scheduler_lib.py").read_text(encoding="utf-8")
    add("PROXY-SYSTEM-L1", "build_l1_runtime_context" in sched and '"role": "system"' in sched)

    dispatch = (VC / "scripts/ag_dispatch.py").read_text(encoding="utf-8")
    add("DISPATCH-L1-INJECT", "build_l1_runtime_context" in dispatch)

    quad = (VC / "scripts/quad-sync-room-gate.py").read_text(encoding="utf-8")
    add("QUAD-IDENTITY-PROBE", "identity_probe_prompt" in quad)

    single = (VC / "scripts/president-single-chat-gate.py").read_text(encoding="utf-8")
    add(
        "SINGLE-CHAT-IDENTITY-PROBE",
        "identity_probe_prompt" in single and "president-single-chat-gate-OK" not in single,
    )

    si = agent_by_member_id("ag-chenfangsi") or {}
    sub = VC / ".cursor/agents/chenfangsi.md"
    sub_ok = sub.is_file() and SYNC_MARKER in sub.read_text(encoding="utf-8")
    add("SUBAGENT-SI-SYNC", sub_ok, str(sub.relative_to(VC)))

    probe = identity_probe_prompt(member_id="ag-chenfangsi", task_id="probe-selftest")
    from ag_identity_lib import l1_body_sha256_prefix, probe_prompt_has_echoed_answers  # noqa: E402

    add(
        "PROBE-NO-ECHO",
        not probe_prompt_has_echoed_answers(probe, member_id="ag-chenfangsi"),
        "prompt must not leak expected field values",
    )

    l1_rel = str(si.get("l1Path") or "data/chenfangsi/AGENTS.md")
    sha = l1_body_sha256_prefix(l1_rel)
    sample = json.dumps(
        {
            "memberId": "ag-chenfangsi",
            "l1Path": l1_rel,
            "l1BodySha256Prefix": sha,
            "mode": "probe-readonly",
        },
        ensure_ascii=False,
    )
    ok, err = validate_identity_probe_output(
        sample,
        member_id="ag-chenfangsi",
        l1_path=l1_rel,
    )
    add("PROBE-VALIDATOR", ok and bool(sha), err or ("missing L1 sha" if not sha else ""))

    ws_si = VC / "vcompany-chenfangsi.code-workspace"
    ws_zhu = VC / "vcompany-chenfangzhu.code-workspace"
    add("WS-SI-EXISTS", ws_si.is_file(), str(ws_si.name))
    add("WS-ZHU-EXISTS", ws_zhu.is_file(), str(ws_zhu.name))

    return {
        "gate": "ag-identity-runtime-gate",
        "ok": not failures,
        "failCount": len(failures),
        "passCount": len(checks) - len(failures),
        "checks": checks,
        "failures": failures,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="L1 运行时接线门禁（断点 A）")
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args()
    report = run_gate()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.gate and not report.get("ok"):
        return 1
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
