#!/usr/bin/env python3
"""B06 各AG的MD 域门禁：roster AGENTS.md 覆盖率 + L1 四层规范 + l1BodySha256 真验。

machineCriteria（B06-EC-BA-AGMD-01）:
  - roster 在册 AG 的 data/<slug>/AGENTS.md 覆盖率=100%（或显式 waive+总裁留痕）
  - L1 不含 projectId/工单绑定
  - l1BodySha256Prefix 可机算
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from vcompany_paths import bootstrap_deploy_env, vcompany_root  # noqa: E402

DEFAULT_ROSTER = "data/roster-id-canonical-v1.json"
DEFAULT_WAIVE = "data/ops/ag-agents-md-waive-v1.json"
MIN_L1_BYTES = 48

# 工单 ID（允许 docs/templates/PROMPT_WO-* 层指针，禁 active WO 绑定）
_WO_ID = re.compile(r"(?<![A-Z_./])WO-(?:DEV|MGMT|TEST|SYS|INFRA|ORG|IPD|REQ|DESIGN|QA|WO)-[A-Z0-9-]+")
_PROJECT_BIND = re.compile(
    r"""projectId\s*[:=]\s*["'](?!<?projectId>?)[^"']+["']""",
    re.IGNORECASE,
)
_WORK_ORDERS_PATH = re.compile(r"work-orders/", re.IGNORECASE)


def _vc_root(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit.resolve()
    env = os.environ.get("AG_IDENTITY_VC_ROOT") or os.environ.get("VCOMPANY_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    bootstrap_deploy_env()
    return vcompany_root()


def _resolve_under(vc: Path, rel: str) -> Path:
    rel = rel.replace("\\", "/").strip()
    if rel.startswith("data/"):
        return (vc / rel).resolve()
    return (vc / rel).resolve()


def load_roster(vc: Path, roster_rel: str | None = None) -> tuple[list[dict], str]:
    rel = roster_rel or os.environ.get("AG_IDENTITY_ROSTER") or DEFAULT_ROSTER
    path = _resolve_under(vc, rel)
    if not path.is_file():
        return [], f"missing roster: {rel}"
    data = json.loads(path.read_text(encoding="utf-8"))
    agents = list(data.get("agents") or [])
    if not agents:
        return [], f"roster empty: {rel}"
    return agents, rel


def load_waive(vc: Path, waive_rel: str | None = None) -> tuple[set[str], set[str], str | None]:
    rel = waive_rel or os.environ.get("AG_IDENTITY_WAIVE") or DEFAULT_WAIVE
    path = _resolve_under(vc, rel)
    if not path.is_file():
        return set(), set(), None
    data = json.loads(path.read_text(encoding="utf-8"))
    signoff = (data.get("presidentSignoffRef") or data.get("signoffRef") or "").strip()
    if not signoff:
        return set(), set(), f"waive missing presidentSignoffRef: {rel}"
    signoff_path = _resolve_under(vc, signoff)
    if not signoff_path.is_file():
        return set(), set(), f"waive signoff missing: {signoff}"
    slugs = {str(x).strip() for x in (data.get("waivedSlugs") or []) if str(x).strip()}
    member_ids = {str(x).strip() for x in (data.get("waivedMemberIds") or []) if str(x).strip()}
    return slugs, member_ids, rel


def agents_md_rel(agent: dict) -> str:
    slug = str(agent.get("slug") or "").strip()
    data_dir = str(agent.get("dataDir") or f"data/{slug}/").replace("\\", "/").rstrip("/")
    return f"{data_dir}/AGENTS.md"


def l1_body_sha256_prefix(text: str) -> str:
    body = (text or "").encode("utf-8")
    if not body:
        return ""
    return hashlib.sha256(body).hexdigest()[:16]


def check_l1_purity(text: str) -> list[str]:
    issues: list[str] = []
    if len((text or "").strip()) < MIN_L1_BYTES:
        issues.append(f"L1 too short (<{MIN_L1_BYTES} bytes)")
    for pat, msg in (
        (_PROJECT_BIND, "L1 binds projectId"),
        (_WORK_ORDERS_PATH, "L1 references work-orders path"),
        (_WO_ID, "L1 references active work-order id"),
    ):
        if pat.search(text or ""):
            issues.append(msg)
    return issues


def run_gate(
    *,
    vc_root: Path | None = None,
    roster_rel: str | None = None,
    waive_rel: str | None = None,
) -> dict:
    vc = _vc_root(vc_root)
    checks: list[dict] = []
    failures: list[str] = []
    agent_rows: list[dict] = []

    def add(cid: str, ok: bool, note: str = "") -> None:
        checks.append({"id": cid, "ok": ok, "note": note})
        if not ok:
            failures.append(f"{cid}: {note}" if note else cid)

    agents, roster_used = load_roster(vc, roster_rel)
    add("ROSTER-LOAD", bool(agents), roster_used if agents else roster_used)

    waived_slugs, waived_member_ids, waive_used = load_waive(vc, waive_rel)
    waive_issue = None
    if waive_used and not waived_slugs and not waived_member_ids:
        waive_issue = waive_used if waive_used.startswith("waive") else f"invalid waive: {waive_used}"
    if waive_issue:
        add("WAIVE-REGISTRY", False, waive_issue)
    else:
        add(
            "WAIVE-REGISTRY",
            True,
            "none" if not waive_used else f"{len(waived_slugs | waived_member_ids)} waived via {waive_used}",
        )

    missing: list[str] = []
    l1_violations: list[str] = []
    present = 0
    waived_count = 0

    for agent in agents:
        slug = str(agent.get("slug") or "").strip()
        member_id = str(agent.get("memberId") or "").strip()
        l1_rel = agents_md_rel(agent)
        l1_path = _resolve_under(vc, l1_rel)
        is_waived = slug in waived_slugs or member_id in waived_member_ids

        row = {
            "slug": slug,
            "memberId": member_id,
            "l1Path": l1_rel,
            "waived": is_waived,
            "present": False,
            "l1BodySha256Prefix": "",
            "l1PurityOk": None,
            "issues": [],
        }

        if is_waived:
            waived_count += 1
            row["present"] = None
            agent_rows.append(row)
            continue

        if not l1_path.is_file():
            missing.append(slug or member_id or l1_rel)
            row["issues"].append("missing AGENTS.md")
            agent_rows.append(row)
            continue

        text = l1_path.read_text(encoding="utf-8")
        if not text.strip():
            missing.append(slug or member_id or l1_rel)
            row["issues"].append("empty AGENTS.md")
            agent_rows.append(row)
            continue

        present += 1
        row["present"] = True
        row["l1BodySha256Prefix"] = l1_body_sha256_prefix(text)
        purity_issues = check_l1_purity(text)
        row["l1PurityOk"] = not purity_issues
        row["issues"] = purity_issues
        if purity_issues:
            l1_violations.append(f"{slug}: {', '.join(purity_issues)}")
        if not row["l1BodySha256Prefix"]:
            l1_violations.append(f"{slug}: l1BodySha256Prefix empty")
        agent_rows.append(row)

    roster_total = len(agents)
    required = roster_total - waived_count
    coverage_ok = present == required and not missing
    add(
        "AGENTS-MD-COVERAGE",
        coverage_ok,
        f"present={present}/{required} roster={roster_total} waived={waived_count}"
        + (f" missing={missing[:5]}" if missing else ""),
    )

    purity_ok = not l1_violations
    add("L1-PURITY", purity_ok, "; ".join(l1_violations[:3]) if l1_violations else "ok")
    add("L1-SHA256", purity_ok or present == 0, "sha256 computed for present L1")

    return {
        "gate": "ag-identity-runtime-gate",
        "mode": "agents-md-coverage",
        "ok": not failures,
        "rosterRef": roster_used,
        "waiveRef": waive_used,
        "coverage": {
            "rosterTotal": roster_total,
            "present": present,
            "waived": waived_count,
            "required": required,
            "missing": missing,
        },
        "checks": checks,
        "failures": failures,
        "agents": agent_rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gate", action="store_true", help="硬门禁：report.ok 须为 true")
    ap.add_argument("--json", action="store_true", help="JSON 输出（默认亦 JSON）")
    ap.add_argument("--roster", help="override roster rel path")
    ap.add_argument("--waive", help="override waive registry rel path")
    args = ap.parse_args()

    report = run_gate(roster_rel=args.roster, waive_rel=args.waive)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.gate and not report.get("ok"):
        return 1
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
