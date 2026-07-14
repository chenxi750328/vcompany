#!/usr/bin/env python3
"""WO 关单（规范日常路径）：verification 全绿 + 提出人确认 → status=done。

不替代测试机判；只在盘上 wo-verify / lastVerify 全绿后把 awaiting_acceptance 收束为 done。
总裁签批留给 version-manifest / build 登记，不在本脚本。

用法:
  python3 scripts/wo-close-after-verify.py --wo WO-XXX --by human-vp \\
    --evidence data/ops/wo-verify/... --note "提出人确认 verification 全绿" --gate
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

CST = timezone(timedelta(hours=8))
EXIT_RE = re.compile(r"(?m)^exit\s*=\s*(\d+)\s*$")


def _now() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def _read_exit(evidence: Path) -> int | None:
    if not evidence.is_file():
        return None
    text = evidence.read_text(encoding="utf-8", errors="replace")
    m = None
    for m in EXIT_RE.finditer(text):
        pass
    return int(m.group(1)) if m else None


def _state_path(wo_id: str) -> Path:
    return VC / "data/wo-agent-execution-state" / f"{wo_id}.json"


def _check_verifications(wo: dict, state: dict) -> list[str]:
    fails: list[str] = []
    last = (state or {}).get("lastVerify") or {}
    wo_id = wo.get("id") or "WO"
    for v in wo.get("verification") or []:
        if not isinstance(v, dict):
            continue
        if v.get("optional") is True:
            continue
        vid = v.get("id") or "?"
        lv = last.get(vid) if isinstance(last.get(vid), dict) else None
        if lv and lv.get("ok") is True and lv.get("exitCode") in (0, "0", None):
            # ok=true with missing exitCode treated as pass only if evidence exists
            if lv.get("exitCode") in (0, "0"):
                continue
            if lv.get("ok") is True and lv.get("evidence"):
                evp = VC / str(lv.get("evidence"))
                if evp.is_file() and _read_exit(evp) == 0:
                    continue

        ev = v.get("evidence") or f"data/ops/wo-verify/{wo_id}-{vid}.txt"
        candidates = [
            VC / ev,
            VC / f"data/ops/wo-verify/{wo_id}-{vid}-verify.txt",
            VC / f"data/ops/wo-verify/{wo_id}-{vid}.txt",
        ]
        exit_code = None
        found = None
        for c in candidates:
            if c.is_file():
                found = c
                exit_code = _read_exit(c)
                if exit_code is not None:
                    break
        if found is None:
            fails.append(f"{vid}: evidence missing ({ev})")
        elif exit_code != 0:
            fails.append(f"{vid}: evidence exit={exit_code} @ {found.relative_to(VC)}")
    return fails


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wo", required=True)
    ap.add_argument("--by", required=True, help="提出人/确认人 memberId（如 human-vp）")
    ap.add_argument("--evidence", required=True, help="确认证据路径（outbox 或 wo-verify 汇总）")
    ap.add_argument("--note", default="")
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args()

    wo_id = args.wo if args.wo.startswith("WO-") else f"WO-{args.wo}"
    wo_path = VC / "data/work-orders" / f"{wo_id}.json"
    if not wo_path.is_file():
        print(json.dumps({"ok": False, "error": f"missing {wo_path}"}, ensure_ascii=False))
        return 2

    evidence = Path(args.evidence)
    if not evidence.is_file():
        # allow repo-relative
        evidence = VC / args.evidence
    if not evidence.is_file():
        print(json.dumps({"ok": False, "error": f"evidence missing: {args.evidence}"}, ensure_ascii=False))
        return 1 if args.gate else 0

    wo = json.loads(wo_path.read_text(encoding="utf-8"))
    st_path = _state_path(wo_id)
    state = json.loads(st_path.read_text(encoding="utf-8")) if st_path.is_file() else {}

    status = (wo.get("status") or "").lower()
    if status in ("done", "closed", "cancelled"):
        print(json.dumps({"ok": True, "skipped": True, "status": status, "woId": wo_id}, ensure_ascii=False))
        return 0
    if status not in ("awaiting_acceptance", "verification_pass", "open"):
        # allow open if verify green (infra edge)
        pass

    fails = _check_verifications(wo, state)
    report = {
        "ok": not fails,
        "woId": wo_id,
        "by": args.by,
        "evidence": str(evidence),
        "fails": fails,
        "prevStatus": wo.get("status"),
    }
    if fails:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if args.gate else 0

    wo["status"] = "done"
    wo["updatedAt"] = _now()
    wo["closedAt"] = _now()
    wo["closedBy"] = args.by
    try:
        wo["closeEvidence"] = evidence.resolve().relative_to(VC.resolve()).as_posix()
    except Exception:
        wo["closeEvidence"] = args.evidence
    wo["closeNote"] = args.note or f"verification 全绿 + 提出人确认 by {args.by}"
    wo_path.write_text(json.dumps(wo, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    state["phase"] = "done"
    state["closedAt"] = wo["closedAt"]
    state["closedBy"] = args.by
    state["closeEvidence"] = wo["closeEvidence"]
    state["updatedAt"] = _now()
    st_path.parent.mkdir(parents=True, exist_ok=True)
    st_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    report["status"] = "done"
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
