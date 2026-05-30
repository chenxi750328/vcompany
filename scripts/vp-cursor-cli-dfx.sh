#!/usr/bin/env bash
# VP Cursor Agent CLI · 可重复 DFX（Design for eXcellence / 诊断）
set -euo pipefail

AGENT="${AGENT_BIN:-/home/cx/.local/bin/agent}"
HOME_DIR="${HOME:-/home/cx}"
PROBE_SEC="${PROBE_SEC:-12}"
RUN_SEC="${RUN_SEC:-25}"
AUTH="/home/cx/.config/cursor/auth.json"
LOG_DIR="/home/cx/vcompany/data"

export HOME="$HOME_DIR"
export PATH="${PATH}:/home/cx/.local/bin"

ts() { date '+%F %T'; }
line() { echo "[$(ts)] $*"; }

line "=== VP Cursor CLI DFX ==="
line "agent=$AGENT version=$("$AGENT" --version 2>/dev/null || echo '?')"
line "user=$(id -un) uid=$(id -u) home=$HOME_DIR"

if [[ -f "$AUTH" ]]; then
  line "auth.json: size=$(stat -c%s "$AUTH") mtime=$(stat -c%y "$AUTH" | cut -d. -f1)"
  if command -v python3 >/dev/null; then
  line "auth keys: $(python3 -c "import json; print(','.join(sorted(json.load(open('$AUTH')))))" 2>/dev/null || echo '?')"
  fi
else
  line "auth.json: MISSING"
fi

line "--- zombie agent --list-models (root/cx) ---"
pgrep -af 'agent.*--list-models' || line "(none)"

line "--- probe: agent --list-models (${PROBE_SEC}s) ---"
set +e
out=$(timeout "$PROBE_SEC" "$AGENT" --list-models 2>&1)
rc=$?
set -e
if [[ $rc -eq 124 ]]; then
  line "PROBE FAIL: timeout>${PROBE_SEC}s (典型：Cursor API 无响应，非缺 auth.json)"
elif [[ $rc -ne 0 ]]; then
  line "PROBE FAIL: exit=$rc"
  echo "$out" | head -5
else
  line "PROBE OK: exit=0"
  echo "$out" | head -8
fi

if [[ -f "$AUTH" ]] && command -v python3 >/dev/null; then
  export CURSOR_API_KEY
  CURSOR_API_KEY=$(python3 -c "import json; print(json.load(open('$AUTH')).get('apiKey',''))")
  line "--- probe with CURSOR_API_KEY from auth (${PROBE_SEC}s) ---"
  set +e
  out2=$(timeout "$PROBE_SEC" "$AGENT" --list-models 2>&1)
  rc2=$?
  set -e
  line "CURSOR_API_KEY probe: exit=$rc2 (124=timeout)"
fi

line "--- run: agent -p --model composer-2-fast (${RUN_SEC}s) ---"
set +e
out3=$(timeout "$RUN_SEC" "$AGENT" -p --trust --workspace /home/cx/vcompany \
  --model composer-2-fast --output-format text --mode ask "只回复：dfx-ok" 2>&1)
rc3=$?
set -e
if [[ $rc3 -eq 124 ]]; then
  line "RUN FAIL: timeout>${RUN_SEC}s (与 president_channel_dispatch 同源)"
else
  line "RUN exit=$rc3"
  echo "$out3" | head -10
fi

line "--- curl api2.cursor.sh ---"
curl -s -m 5 -o /dev/null -w "http_code=%{http_code}\n" https://api2.cursor.sh/ || line "curl failed"

line "--- 18793 proxy chat (15s) ---"
curl -s -m 15 http://127.0.0.1:18793/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"composer-2-fast","messages":[{"role":"user","content":"ping"}],"stream":false}' \
  | head -c 280
echo
line "=== end ==="
