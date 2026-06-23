#!/usr/bin/env bash
# IDE 内置 /loop · Dynamic 模式（全 AG 共用 arm 脚本）
# 用法: ag-ide-loop-dynamic.sh <role> [interval_sec]
# 例:   ag-ide-loop-dynamic.sh vp 600
# notify: registry 内 notifyPattern（VP 默认 ^AGENT_LOOP_WAKE_vp）
set -euo pipefail
VC="/home/cx/vcompany"
cd "$VC"
ROLE="${1:?role required: vp|chenfangsi|chenfangzhu|neuro}"
INTERVAL="${2:-}"
SENTINEL_LOG="$(python3 -c "
import json,sys
from pathlib import Path
sys.path.insert(0,'scripts')
from ag_loop_health_lib import role_config, VC
c=role_config(sys.argv[1])
p=Path(c.get('sentinelLog',''))
if not p.is_absolute(): p=VC/p
print(p if c.get('sentinelLog') else VC/'data/.vp-loop-sentinel.jsonl')
" "$ROLE")"
PREFIX="$(python3 -c "
import sys; sys.path.insert(0,'scripts')
from ag_loop_health_lib import role_config
print(role_config(sys.argv[1]).get('sentinelPrefix','AGENT_LOOP_WAKE'))
" "$ROLE")"
if [[ -z "$INTERVAL" ]]; then
  INTERVAL="$(python3 -c "
import sys; sys.path.insert(0,'scripts')
from ag_loop_health_lib import role_config
print(role_config(sys.argv[1]).get('defaultIntervalSec',600))
" "$ROLE")"
fi

touch "$SENTINEL_LOG"
echo "[loop] role=${ROLE} notify=${PREFIX} fallback=${INTERVAL}s $(date -Iseconds)" >&2
python3 scripts/ag_loop_health_lib.py record --role "$ROLE" --kind startup --field "intervalSec=${INTERVAL}" >/dev/null

tail -Fn0 "$SENTINEL_LOG" | while read -r line; do
  [[ -n "$line" ]] && echo "${PREFIX} ${line}"
done &

while true; do
  sleep "$INTERVAL"
  python3 scripts/ag-ide-loop-heartbeat.py --role "$ROLE"
done
