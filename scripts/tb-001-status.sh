#!/bin/bash
# TB-001 团建状态汇总 → data/tb-001-summary.json
set -euo pipefail
VC=/home/cx/vcompany
ROSTER="$VC/dashboard/tb-001-roster.json"
OUT="$VC/data/tb-001-summary.json"
mkdir -p "$VC/data"
python3 <<'PY'
import json
from datetime import datetime, timezone
from pathlib import Path

vc = Path("/home/cx/vcompany")
roster_path = vc / "dashboard/tb-001-roster.json"
roster = json.loads(roster_path.read_text(encoding="utf-8"))
agents = roster.get("agents", [])
status_map = {"green": "🟢", "done": "🟢", "yellow": "🟡", "red": "🔴", "pending": "⏳"}
counts = {}
for a in agents:
    s = a.get("status", "pending")
    counts[s] = counts.get(s, 0) + 1
spent = sum(float(a.get("costCny") or 0) for a in agents)
summary = {
    "taskId": "TB-001",
    "ts": datetime.now(timezone.utc).astimezone().isoformat(),
    "totalAgents": len(agents),
    "byStatus": counts,
    "spentCny": spent,
    "capCny": roster.get("capCny", 50),
    "rosterStatus": roster.get("status", "unknown"),
}
out = vc / "data/tb-001-summary.json"
out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False))
PY
# 若 roster 已有 score，合并团建评分摘要
if grep -q '"score"' "$ROSTER" 2>/dev/null && grep -qv '"score": null' "$ROSTER" 2>/dev/null; then
  bash "$(dirname "$0")/tb-001-score.sh" 2>/dev/null || true
fi
