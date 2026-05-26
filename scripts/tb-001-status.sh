#!/bin/bash
# TB-001 团建状态汇总 → data/tb-001-summary.json
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export VC="$ROOT"
mkdir -p "$VC/data"
python3 <<'PY'
import json
import os
from datetime import datetime, timezone
from pathlib import Path

vc = Path(os.environ["VC"])
roster_path = vc / "dashboard/tb-001-roster.json"
roster = json.loads(roster_path.read_text(encoding="utf-8"))
agents = roster.get("agents", [])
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
if python3 -c "
import json, os
from pathlib import Path
p = Path(os.environ['VC']) / 'dashboard/tb-001-roster.json'
agents = json.loads(p.read_text(encoding='utf-8')).get('agents', [])
raise SystemExit(0 if any(a.get('score') is not None for a in agents) else 1)
"; then
  bash "$(dirname "$0")/tb-001-score.sh" 2>/dev/null || true
fi
