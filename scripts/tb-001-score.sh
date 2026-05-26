#!/bin/bash
# TB-001 团建评分汇总 → 更新 data/tb-001-summary.json（含 teamScore）
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export VC="$ROOT"
python3 <<'PY'
import json
import os
from datetime import datetime, timezone
from pathlib import Path

vc = Path(os.environ["VC"])
roster_path = vc / "dashboard/tb-001-roster.json"
bench_path = vc / "data/tb-001-benchmark.json"
roster = json.loads(roster_path.read_text(encoding="utf-8"))
bench = json.loads(bench_path.read_text(encoding="utf-8"))
weights = bench.get("scoreWeights", {
    "delivery": 0.25, "quality": 0.25, "cost": 0.1, "discipline": 0.1,
    "latency": 0.15, "throughput": 0.15,
})
perf = bench.get("perfDefaults", {})
per_cap = float(bench.get("perAgentCapCny", 2))
team_cap = float(roster.get("capCny", 50))
thresh = bench.get("passThreshold", {})

agents = roster.get("agents", [])
scored = []
for a in agents:
    parts = dict(a.get("scoreParts") or {})
    lat = a.get("latencySec")
    if lat is not None and parts.get("latency") is None:
        th = perf.get("latencySec", {})
        lat = float(lat)
        if lat <= th.get("excellent", 300):
            parts["latency"] = 100
        elif lat <= th.get("good", 600):
            parts["latency"] = 80
        elif lat <= th.get("pass", 1200):
            parts["latency"] = 60
        else:
            parts["latency"] = 40
    if parts.get("throughput") is None and a.get("status") in ("green", "done", "🟢"):
        parts["throughput"] = perf.get("singleTaskThroughputDefault", 80)
    sc = a.get("score")
    if sc is None and parts:
        sc = sum(float(parts.get(k, 0) or 0) * float(weights.get(k, 0)) for k in weights)
        sc = round(sc, 1)
    if sc is not None:
        scored.append(float(sc))

def grade(s: float) -> str:
    if s >= 90:
        return "A"
    if s >= 75:
        return "B"
    if s >= 60:
        return "C"
    if s >= 40:
        return "D"
    return "F"

green = sum(1 for a in agents if a.get("status") in ("green", "done", "🟢"))
total = len(agents)
participation = green / total if total else 0
mean_score = sum(scored) / len(scored) if scored else None
spent = sum(float(a.get("costCny") or 0) for a in agents)

cost_team = 100.0
if spent > team_cap:
    cost_team = max(0, 100 - (spent - team_cap) / 5 * 5)

summary = {
    "taskId": "TB-001",
    "ts": datetime.now(timezone.utc).astimezone().isoformat(),
    "totalAgents": total,
    "greenCount": green,
    "participationRate": round(participation, 3),
    "scoredAgents": len(scored),
    "meanScore": round(mean_score, 1) if mean_score is not None else None,
    "spentCny": spent,
    "capCny": team_cap,
    "costTeamScore": cost_team,
    "passThreshold": thresh,
    "teamPass": {
        "participationOk": participation >= thresh.get("participationRate", 0.95),
        "meanScoreOk": mean_score is not None and mean_score >= thresh.get("weightedMeanScore", 70),
        "costOk": spent <= team_cap,
    },
    "grades": {g: sum(1 for s in scored if grade(s) == g) for g in "ABCDF"},
    "l1Eligible": sum(1 for s in scored if s >= thresh.get("individualL1MinScore", 60)),
}
summary["teamPass"]["allOk"] = all(summary["teamPass"].values()) and len(scored) >= total * 0.9

out = vc / "data/tb-001-summary.json"
out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False, indent=2))
PY
