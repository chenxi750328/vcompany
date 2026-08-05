#!/usr/bin/env python3
"""VP 流程内完备性门禁 · 把事后第三方审计常见 P0 前移为机读 FAIL。

模式（--mode）：
  peer-declared       WO 声明 peer 须有 outbox 留痕
  cp1-spotcheck       派发前 CP-1 轻核验留痕（陈克劳 AP-CP1-SKIP）
  ccb-baseline        触及规范底线的 CCB 须总裁列席/批准
  ec-literal          build EC 含「系统测」时禁止仅用对齐门冒充
  release-preflight   拟「待签批」/登 build 前总检
  pre-dispatch        = peer-declared + cp1-spotcheck（checker 派发前）

用法:
  python3 scripts/vp-inflow-process-gate.py --mode release-preflight --build B07 --gate
  python3 scripts/vp-inflow-process-gate.py --mode pre-dispatch --wo WO-TEST-B07-SYS-EXEC-01 --gate
  python3 scripts/vp-inflow-process-gate.py --mode ccb-baseline --topic CCB-C10-B07-EC1-SEMANTIC-DOWNGRADE-01 --gate
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from vcompany_paths import VC  # noqa: E402
from wo_release_plan_lib import load_release_plan  # noqa: E402

CST = timezone(timedelta(hours=8))
CFG_REL = "data/ops/vp-inflow-process-gates-v1.json"
BASELINE_REL = "data/ops/president-signoff/PRESIDENT-BASELINE-CHALLENGE-GATE-20260715.json"
SPOT_DIR = "data/ops/wo-spotcheck"


def _now() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def _load_cfg() -> dict:
    p = VC / CFG_REL
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def _wo_path(wo_id: str) -> Path:
    wid = wo_id if wo_id.startswith("WO-") else f"WO-{wo_id}"
    return VC / "data/work-orders" / f"{wid}.json"


def _load_wo(wo_id: str) -> dict:
    p = _wo_path(wo_id)
    if not p.is_file():
        raise FileNotFoundError(str(p))
    return json.loads(p.read_text(encoding="utf-8"))


def _peer_member(wo: dict) -> str | None:
    pr = wo.get("peerReview") or wo.get("peerReviewer") or {}
    if isinstance(pr, str) and pr.strip():
        return pr.strip()
    if isinstance(pr, dict):
        return (pr.get("memberId") or pr.get("id") or "").strip() or None
    return None


def _ag_dir(member_id: str) -> Path:
    # ag-chenzhengqiu → data/chenzhengqiu
    mid = member_id
    if mid.startswith("ag-"):
        mid = mid[3:]
    return VC / "data" / mid / "outbox"


def check_peer_declared(wo_id: str) -> dict:
    issues: list[str] = []
    wo = _load_wo(wo_id)
    member = _peer_member(wo)
    if not member:
        return {"ok": True, "skipped": True, "reason": "no peerReview declared"}
    if wo.get("peerWaived") is True:
        return {"ok": True, "waived": True, "member": member}
    status = (wo.get("status") or "").lower()
    # 派发前/执行中尚无 outbox 属正常；终态才 fail-closed（AP-PEER-DECLARED）
    if status in ("open", "in_progress", "blocked", "ready"):
        return {
            "ok": True,
            "deferred": True,
            "member": member,
            "reason": f"status={status}: peer outbox required at awaiting_acceptance/done",
        }
    outbox = _ag_dir(member)
    if not outbox.is_dir():
        issues.append(f"peer outbox dir missing: {outbox.relative_to(VC)}")
    else:
        hits = []
        for fp in sorted(outbox.glob("*.json")):
            try:
                d = json.loads(fp.read_text(encoding="utf-8"))
            except Exception:
                continue
            text = json.dumps(d, ensure_ascii=False)
            if wo_id in text or wo_id in fp.name:
                hits.append(str(fp.relative_to(VC)))
        if not hits:
            issues.append(
                f"peerReview={member} declared but no outbox JSON mentioning {wo_id} "
                f"under {outbox.relative_to(VC)} (补真 peer 或设 peerWaived+留痕)"
            )
    return {"ok": not issues, "member": member, "issues": issues}


def check_cp1_spotcheck(wo_id: str, *, allow_legacy: bool = False) -> dict:
    issues: list[str] = []
    spot = VC / SPOT_DIR / f"{wo_id}-cp1.json"
    if spot.is_file():
        d = json.loads(spot.read_text(encoding="utf-8"))
        need = ["checkedAt", "checker", "findings"]
        missing = [k for k in need if k not in d]
        if missing:
            issues.append(f"cp1 spotcheck incomplete keys: {missing}")
        return {"ok": not issues, "path": str(spot.relative_to(VC)), "issues": issues}
    if allow_legacy:
        return {
            "ok": True,
            "skipped": True,
            "reason": "allow_legacy: CP-1 not enforced for legacy WO",
        }
    issues.append(
        f"missing {SPOT_DIR}/{wo_id}-cp1.json — "
        "S2 lint 后、S3 派发前须写 CP-1 轻核验（Q-TST挂接/CR排程/QA排程/peer声明可兑）"
    )
    return {"ok": False, "issues": issues}


def _topic_path(topic_id: str) -> Path:
    name = topic_id if topic_id.endswith(".json") else f"{topic_id}.json"
    return VC / "data/ccb-topics" / name


def _touches_baseline(topic: dict, cfg: dict) -> bool:
    markers = cfg.get("baselineChallengeMarkers") or []
    blob = json.dumps(topic, ensure_ascii=False)
    if topic.get("requiresPresident") is True:
        return True
    if topic.get("changeClass") in ("CCB-5", "CCB-6", "CCB-1"):
        # pathScope / 验收 / Charter — 保守：再看文案
        pass
    for m in markers:
        if m and m in blob:
            return True
    title = topic.get("title") or ""
    if "exitCriteria" in blob or "降级" in title or "SEMANTIC" in (topic.get("topicId") or ""):
        return True
    return False


def check_ccb_baseline(topic_id: str, cfg: dict | None = None) -> dict:
    cfg = cfg or _load_cfg()
    issues: list[str] = []
    p = _topic_path(topic_id)
    if not p.is_file():
        return {"ok": False, "issues": [f"missing topic {p.relative_to(VC)}"]}
    topic = json.loads(p.read_text(encoding="utf-8"))
    verdict = (topic.get("verdict") or "").upper()
    status = (topic.get("status") or "").lower()

    if status == "invalidated" or verdict in ("INVALID", "INVALIDATED"):
        return {
            "ok": True,
            "note": "topic already INVALID/invalidated — not usable as pass basis",
            "verdict": verdict,
            "status": status,
        }

    if not _touches_baseline(topic, cfg):
        return {"ok": True, "skipped": True, "reason": "topic does not appear to challenge baseline"}

    if topic.get("requiresPresident") is not True:
        issues.append("baseline-challenge topic must set requiresPresident=true")

    president_ok = bool(
        topic.get("presidentAttended")
        or topic.get("presidentApprovalRef")
        or topic.get("presidentWaiverRef")
        or (isinstance(topic.get("attendees"), list) and "human-president" in topic.get("attendees"))
    )
    if verdict == "PASS" and not president_ok:
        issues.append(
            "verdict=PASS on baseline-challenge without presidentAttended/"
            "presidentApprovalRef/presidentWaiverRef/attendees含human-president "
            "→ 违反 PRESIDENT-BASELINE-CHALLENGE-GATE（CCB 不得单独降级）"
        )

    baseline = VC / BASELINE_REL
    if not baseline.is_file():
        issues.append(f"missing president baseline gate file: {BASELINE_REL}")

    return {
        "ok": not issues,
        "touchesBaseline": True,
        "verdict": verdict,
        "issues": issues,
        "presidentOk": president_ok,
    }


def _find_build(build_code: str) -> dict | None:
    try:
        plan = load_release_plan()
    except FileNotFoundError:
        return None
    code = build_code.upper()
    if not code.startswith("B") and not code.startswith("V1"):
        code = build_code
    for b in plan.get("builds") or []:
        if b.get("buildCode") == build_code or b.get("buildCode") == code:
            return b
        if b.get("id") == build_code or str(b.get("id", "")).endswith(build_code):
            return b
    return None


def check_ec_literal(build_code: str, cfg: dict | None = None) -> dict:
    cfg = cfg or _load_cfg()
    issues: list[str] = []
    notes: list[str] = []
    b = _find_build(build_code)
    if not b:
        return {"ok": False, "issues": [f"build {build_code} not in release-plan"]}
    ecs = b.get("exitCriteria") or []
    hints = (cfg.get("ecKeywordHints") or {}).get("系统测") or {}
    sys_ecs = [e for e in ecs if isinstance(e, str) and "系统测" in e]
    if not sys_ecs:
        return {"ok": True, "skipped": True, "reason": "no 系统测 in exitCriteria", "exitCriteria": ecs}

    # Look for SYS evidence under wo-verify
    verify_root = VC / "data/ops/wo-verify"
    sys_hits: list[str] = []
    align_only_hits: list[str] = []
    if verify_root.is_dir():
        for fp in verify_root.rglob("*"):
            if not fp.is_file():
                continue
            name = fp.name
            rel = str(fp.relative_to(VC))
            low = name.lower()
            if "sys" in low or "pytest" in low or build_code.lower() in low and "sys" in low:
                # evidence file claiming SYS
                text = fp.read_text(encoding="utf-8", errors="replace")[:8000]
                if re.search(r"(?m)^exit\s*=\s*0\s*$", text) or '"ok": true' in text:
                    if any(h in text or h in rel for h in (hints.get("requireEvidenceHints") or ["SYS", "pytest", "tests/system"])):
                        if "alignment" in low or "slice-integration" in low or "ALIGN" in name:
                            align_only_hits.append(rel)
                        else:
                            sys_hits.append(rel)

    # tests/system source present?
    sys_dir = VC / "tests/system"
    src_py = list(sys_dir.glob("test_*.py")) if sys_dir.is_dir() else []
    if not src_py:
        issues.append(
            "exitCriteria 含『系统测』但 tests/system/ 无 test_*.py 源码 "
            "（仅 __pycache__/.pyc 不算；对齐门绿不满足 EC 字面）"
        )

    if not sys_hits and src_py:
        issues.append(
            "有 tests/system 源码但 wo-verify 未发现带 exit=0 的 SYS/pytest 证据 "
            "（须真跑并落盘，禁止只用 m0-ft-sr-slice-gate / alignment gate）"
        )
    elif not sys_hits and not src_py:
        # already issued missing source
        notes.append("亦未见 B07-SYS / pytest 类 wo-verify 绿证")

    # forbid sole alignment as claimed satisfaction
    live = b.get("liveProbe") or {}
    if live.get("sliceIntegrationGate") == "pass" and not sys_hits and not src_py:
        notes.append("liveProbe 仅记录 slice-integration pass — 不得记为 EC 系统测满足")

    # downgrade attempt still marked invalid is good; active downgrade text is bad
    ec0 = sys_ecs[0] if sys_ecs else ""
    if "对齐门禁" in ec0 and "系统测" not in ec0:
        issues.append("EC 文案已降级为对齐门禁——违反禁降级底线（除非总裁列席 CCB 批准）")

    return {
        "ok": not issues,
        "exitCriteria": ecs,
        "sysExitCriteria": sys_ecs,
        "sysSourcePy": [str(p.relative_to(VC)) for p in src_py],
        "sysVerifyHits": sys_hits[:20],
        "issues": issues,
        "notes": notes,
    }


def check_release_preflight(build_code: str, cfg: dict | None = None) -> dict:
    cfg = cfg or _load_cfg()
    issues: list[str] = []
    sections: dict = {}

    if not (VC / BASELINE_REL).is_file():
        issues.append(f"missing {BASELINE_REL}")
    sections["baselineFile"] = (VC / BASELINE_REL).is_file()

    b = _find_build(build_code)
    if not b:
        return {"ok": False, "issues": [f"build {build_code} missing"]}

    # invalidated downgrade must not be treated as basis
    ec_dn = b.get("ecDowngrade") or {}
    if ec_dn.get("status") == "invalidated_no_president":
        sections["ecDowngrade"] = "invalidated_ok"
    attempted = ec_dn.get("attemptedTopic")
    if attempted:
        ccb = check_ccb_baseline(attempted, cfg)
        sections["attemptedDowngradeCcb"] = ccb
        if (ccb.get("verdict") or "").upper() == "PASS" and ccb.get("ok") is False:
            issues.append("降级 CCB 仍呈 PASS 且未过总裁门 — 禁止作为放行依据")

    ec = check_ec_literal(build_code, cfg)
    sections["ecLiteral"] = ec
    if not ec.get("ok"):
        issues.extend(ec.get("issues") or [])

    # process audit / content — soft require paths mentioning build
    qa_hits = {
        "processAudit": list((VC / "data/chenfangse/outbox").glob(f"*{build_code}*"))
        if (VC / "data/chenfangse/outbox").is_dir()
        else [],
        "content": list((VC / "data/chenzhenggu/outbox").glob(f"*{build_code}*"))
        if (VC / "data/chenzhenggu/outbox").is_dir()
        else [],
    }
    sections["qaPaths"] = {
        k: [str(p.relative_to(VC)) for p in v] for k, v in qa_hits.items()
    }
    # historical QA without SYS ec satisfaction is NOT enough — warn as issue if EC fails
    if not ec.get("ok"):
        if qa_hits["processAudit"] or qa_hits["content"]:
            issues.append(
                "存在历史 processAudit/内容门，但 EC『系统测』字面未满足 — "
                "不得用旧 QA 包把 todo 置待签批；须系统测交付后刷新审计"
            )
        else:
            issues.append("缺 processAudit / 内容门盘产（登记前硬门先例）")

    # manifest must not already claim this build if still blocked
    try:
        man = json.loads((VC / "data/version-manifest.json").read_text(encoding="utf-8"))
        cur = (man.get("current") or {}).get("build")
        sections["manifestBuild"] = cur
    except Exception as e:
        issues.append(f"version-manifest unreadable: {e}")

    return {
        "ok": not issues,
        "build": build_code,
        "buildStatus": b.get("status"),
        "sections": sections,
        "issues": issues,
    }


def check_pre_dispatch(wo_id: str, *, allow_legacy: bool = False) -> dict:
    peer = check_peer_declared(wo_id)
    cp1 = check_cp1_spotcheck(wo_id, allow_legacy=allow_legacy)
    issues = []
    if not peer.get("ok"):
        issues.extend(peer.get("issues") or ["peer-declared fail"])
    if not cp1.get("ok"):
        issues.extend(cp1.get("issues") or ["cp1 fail"])
    return {"ok": not issues, "peer": peer, "cp1": cp1, "issues": issues}


def write_cp1_template(wo_id: str, checker: str = "human-vp") -> Path:
    d = VC / SPOT_DIR
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{wo_id}-cp1.json"
    # inspect WO for checklist-ish gaps
    findings = []
    try:
        wo = _load_wo(wo_id)
        qgs = [
            (v.get("id"), v.get("qualityGoalId"))
            for v in (wo.get("verification") or [])
            if isinstance(v, dict)
        ]
        findings.append({"id": "V-QUALITY-GOALS", "observed": qgs})
        kind = (wo.get("kind") or "").lower()
        if kind == "test":
            ids = {str(q[1] or "") for q in qgs}
            if "Q-TST-001" not in ids and "Q-TST-002" not in ids:
                findings.append(
                    {
                        "id": "P-3",
                        "severity": "WARN",
                        "msg": "test WO 未挂 Q-TST-001/002 — 登记前须补或显式 defer+总裁/CCB(须总裁)",
                    }
                )
        member = _peer_member(wo)
        if member:
            findings.append({"id": "P-PEER", "msg": f"peer declared {member} — 派发后须有 outbox"})
    except FileNotFoundError as e:
        findings.append({"id": "ERR", "msg": str(e)})
    doc = {
        "schemaVersion": "wo-cp1-spotcheck-v1",
        "woId": wo_id,
        "checkedAt": _now(),
        "checker": checker,
        "findings": findings,
        "ruling": "SPOTCHECKED — 非验收 PASS；仅证明派发前扫过完备性",
    }
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--mode",
        required=True,
        choices=[
            "peer-declared",
            "cp1-spotcheck",
            "ccb-baseline",
            "ec-literal",
            "release-preflight",
            "pre-dispatch",
            "write-cp1",
        ],
    )
    ap.add_argument("--wo", default="")
    ap.add_argument("--build", default="B07")
    ap.add_argument("--topic", default="")
    ap.add_argument("--checker", default="human-vp")
    ap.add_argument("--allow-legacy", action="store_true")
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args()
    cfg = _load_cfg()

    try:
        if args.mode == "peer-declared":
            if not args.wo:
                raise SystemExit("--wo required")
            report = check_peer_declared(args.wo)
        elif args.mode == "cp1-spotcheck":
            if not args.wo:
                raise SystemExit("--wo required")
            report = check_cp1_spotcheck(args.wo, allow_legacy=args.allow_legacy)
        elif args.mode == "write-cp1":
            if not args.wo:
                raise SystemExit("--wo required")
            path = write_cp1_template(args.wo, args.checker)
            report = {"ok": True, "wrote": str(path.relative_to(VC))}
        elif args.mode == "ccb-baseline":
            if not args.topic:
                raise SystemExit("--topic required")
            report = check_ccb_baseline(args.topic, cfg)
        elif args.mode == "ec-literal":
            report = check_ec_literal(args.build, cfg)
        elif args.mode == "release-preflight":
            report = check_release_preflight(args.build, cfg)
        elif args.mode == "pre-dispatch":
            if not args.wo:
                raise SystemExit("--wo required")
            report = check_pre_dispatch(args.wo, allow_legacy=args.allow_legacy)
        else:
            report = {"ok": False, "issues": [f"unknown mode {args.mode}"]}
    except FileNotFoundError as e:
        report = {"ok": False, "issues": [str(e)]}

    report["mode"] = args.mode
    report["ranAt"] = _now()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.gate and not report.get("ok"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
