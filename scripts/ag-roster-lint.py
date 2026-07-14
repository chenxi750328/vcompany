#!/usr/bin/env python3
"""AG 编制 lint — L1/L2/CHECKLIST 机械验收（VP P1 · 2026-07-09）。"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from vcompany_paths import VC

ROSTER = VC / "data/projects/vcompany-v1/roster.json"
ROLES_DIR = VC / "docs/04-ops/roles"
CHECKLISTS = VC / "data/role-standards/checklists"
L1_MAX = 40

L1_FORBIDDEN = re.compile(
    r"M0\s*五栈|subagent_type|integrationVerdict|processAudit|WO-MGMT-M0",
    re.I,
)
CHECKLIST_REF = re.compile(r"checklists/([a-z0-9_-]+-v1\.json)", re.I)
L2_SECTIONS = [f"## {i}." for i in range(1, 7)]
INV_ROLES = frozenset({"测试.md", "QA.md", "架构师.md"})


def _load_json(p: Path) -> dict | list | None:
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _fail(checks: list[dict], cid: str, msg: str, *, path: str = "") -> None:
    checks.append({"id": cid, "ok": False, "path": path, "message": msg})


def _ok(checks: list[dict], cid: str, msg: str = "ok", *, path: str = "") -> None:
    checks.append({"id": cid, "ok": True, "path": path, "message": msg})


def lint_l1(path: Path, checks: list[dict], *, member_id: str) -> None:
    rel = str(path.relative_to(VC))
    if not path.is_file():
        _fail(checks, "L1-PTR-RESOLVE", f"missing L1: {member_id}", path=rel)
        return
    text = path.read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) > L1_MAX:
        _fail(checks, "L1-LINE-COUNT", f"{len(lines)} lines > {L1_MAX}", path=rel)
    else:
        _ok(checks, "L1-LINE-COUNT", path=rel)
    for sec in ("## 1.", "## 2.", "## 3."):
        if sec not in text:
            _fail(checks, "L1-SECTIONS", f"missing {sec}", path=rel)
            break
    else:
        _ok(checks, "L1-SECTIONS", path=rel)
    if L1_FORBIDDEN.search(text):
        _fail(checks, "L1-NO-TASK", "hardcoded task/RACI pattern", path=rel)
    else:
        _ok(checks, "L1-NO-TASK", path=rel)
    for ptr in ("L2", "L3", "L4"):
        if ptr not in text:
            _fail(checks, "L1-PTR-RESOLVE", f"missing {ptr} pointer", path=rel)
    else:
        _ok(checks, "L1-PTR-RESOLVE", path=rel)


def lint_l2(path: Path, checks: list[dict]) -> None:
    rel = str(path.relative_to(VC))
    if not path.is_file():
        _fail(checks, "L2-EXISTS", "missing L2 role file", path=rel)
        return
    text = path.read_text(encoding="utf-8")
    for sec in L2_SECTIONS:
        if sec not in text:
            _fail(checks, "L2-SIX-SECTIONS", f"missing {sec}", path=rel)
            return
    _ok(checks, "L2-SIX-SECTIONS", path=rel)
    if path.name in INV_ROLES and "INV" not in text:
        _fail(checks, "L2-INV-DUTY", "validation role missing INV duty", path=rel)
    elif path.name in INV_ROLES:
        _ok(checks, "L2-INV-DUTY", path=rel)
    for m in CHECKLIST_REF.finditer(text):
        ck = CHECKLISTS / m.group(1)
        if not ck.is_file():
            _fail(checks, "L2-CHECKLIST-EXISTS", f"missing {m.group(1)}", path=rel)
        else:
            _ok(checks, "L2-CHECKLIST-EXISTS", m.group(1), path=rel)


def lint_prompt_inv(checks: list[dict]) -> None:
    p = VC / "docs/templates/PROMPT_WO-TEST-测试.md"
    rel = str(p.relative_to(VC))
    if not p.is_file():
        _fail(checks, "L4-INV-GATE", "missing PROMPT_WO-TEST", path=rel)
        return
    text = p.read_text(encoding="utf-8")
    if "INV" in text or "zero-coverage" in text:
        _ok(checks, "L4-INV-GATE", path=rel)
    else:
        _fail(checks, "L4-INV-GATE", "test PROMPT missing INV gate", path=rel)


def run_lint(*, scope: str = "all") -> dict:
    checks: list[dict] = []
    roster = _load_json(ROSTER) or {}
    agents = roster.get("agents") or []
    summary = roster.get("summary") or {}
    if summary.get("agentCount") != len(agents):
        _fail(checks, "ROSTER-SUMMARY", "agentCount mismatch", path=str(ROSTER.relative_to(VC)))
    else:
        _ok(checks, "ROSTER-SUMMARY", path=str(ROSTER.relative_to(VC)))

    seen_l2: set[str] = set()
    for a in agents:
        l1 = VC / (a.get("l1Path") or "")
        if scope in ("all", "l1"):
            lint_l1(l1, checks, member_id=a.get("memberId", ""))
        l2ref = a.get("l2RoleRef") or ""
        if l2ref and l2ref not in seen_l2:
            seen_l2.add(l2ref)
            if scope in ("all", "l2"):
                lint_l2(VC / l2ref, checks)

    if scope in ("all", "l4"):
        lint_prompt_inv(checks)

    fails = [c for c in checks if not c["ok"]]
    return {
        "ok": len(fails) == 0,
        "failCount": len(fails),
        "passCount": len(checks) - len(fails),
        "checks": checks,
    }


def main() -> None:
    p = argparse.ArgumentParser(description="AG roster / L1 / L2 lint")
    p.add_argument("--gate", action="store_true", help="exit 1 on any FAIL")
    p.add_argument("--scope", choices=["all", "l1", "l2", "l4"], default="all")
    args = p.parse_args()
    result = run_lint(scope=args.scope)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.gate and not result["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
