#!/usr/bin/env python3
"""
Evolution proposals from TB-001 tape (Observe→Evaluate→Decide draft).

M0: print JSON only; never apply matrix. VP must approve (optimizer.step).
See: docs/05-arch/AG能力自我演进架构_V1.md
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
ROSTER = ROOT / "dashboard/tb-001-roster.json"
SUMMARY = ROOT / "data/tb-001-summary.json"
BENCH = ROOT / "data/tb-001-benchmark.json"
OUT_DIR = ROOT / "data/evolution-proposals"


def _load_json(path: Path) -> dict | list | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def propose_from_roster(
    task_id: str = "TB-001",
    l1_min_score: float = 60.0,
) -> list[dict]:
    roster = _load_json(ROSTER)
    if not isinstance(roster, dict):
        return []
    bench = _load_json(BENCH) or {}
    thresh = (bench.get("passThreshold") or {}).get("individualL1MinScore", l1_min_score)
    proposals: list[dict] = []
    for a in roster.get("agents", []):
        agent_id = a.get("agentId")
        if not agent_id:
            continue
        score = a.get("score")
        status = a.get("status", "")
        artifact_ok = a.get("artifactOk")
        pid = f"evo-{task_id.lower()}-{agent_id}-{uuid4().hex[:8]}"
        evidence = {
            "taskId": task_id,
            "benchmarkId": a.get("benchmarkId"),
            "score": score,
            "latencySec": a.get("latencySec"),
            "costCny": a.get("costCny"),
            "artifactOk": artifact_ok,
            "status": status,
        }
        if status in ("green", "done", "🟢") and score is not None and float(score) >= thresh:
            proposals.append(
                {
                    "proposalId": pid,
                    "agentId": agent_id,
                    "dimension": "skill",
                    "action": "level_up",
                    "from": {"level": "L0"},
                    "to": {"level": "L1"},
                    "evidence": evidence,
                    "status": "proposed",
                    "note": "VP batch rule: TB-001 score>=threshold; not applied",
                }
            )
        elif status in ("failed_final", "red", "🔴") or (
            score is not None and float(score) < 40
        ):
            proposals.append(
                {
                    "proposalId": pid,
                    "agentId": agent_id,
                    "dimension": "skill",
                    "action": "level_down",
                    "from": {"level": "L0"},
                    "to": {"level": "L0", "flag": "review"},
                    "evidence": evidence,
                    "status": "proposed",
                    "note": "Hold L1; VP review required",
                }
            )
        if a.get("lastErrorCode") == "E3":
            proposals.append(
                {
                    "proposalId": f"{pid}-disc",
                    "agentId": agent_id,
                    "dimension": "cost",
                    "action": "route_block",
                    "from": {"channel": a.get("channel")},
                    "to": {"blockHighCost": True},
                    "evidence": {**evidence, "lastErrorCode": "E3"},
                    "status": "proposed",
                    "note": "Discipline; VP may freeze route",
                }
            )
    return proposals


def main() -> int:
    ap = argparse.ArgumentParser(description="Draft evolution proposals (no apply)")
    ap.add_argument("--task", default="TB-001")
    ap.add_argument("--write", action="store_true", help="write data/evolution-proposals/draft-*.json")
    args = ap.parse_args()
    proposals = propose_from_roster(task_id=args.task)
    payload = {
        "generatedAt": datetime.now(timezone.utc).astimezone().isoformat(),
        "taskId": args.task,
        "proposalCount": len(proposals),
        "summaryRef": str(SUMMARY) if SUMMARY.is_file() else None,
        "analogy": "decide=gradient_direction; apply=VP_optimizer_step",
        "proposals": proposals,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.write:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        out = OUT_DIR / f"draft-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        out.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {out}", file=sys.stderr)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
