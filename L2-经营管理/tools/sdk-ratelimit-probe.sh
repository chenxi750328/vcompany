#!/usr/bin/env bash
# Measure the upstream Cursor model-list rate limit through a temp gateway instance.
# Usage: tools/sdk-ratelimit-probe.sh [port] [n_requests]
set -uo pipefail
APP=/home/cx/.local/share/cursor-openai-gateway
PORT="${1:-45332}"
N="${2:-40}"
KEY="$(grep -o 'CURSOR_API_KEY=.*' "$APP/.env" | cut -d= -f2)"

export PORT HOST=127.0.0.1 CURSOR_API_KEY="$KEY"

node "$APP/dist/index.js" >/tmp/rl-$PORT.log 2>&1 &
PID=$!

for _ in $(seq 1 40); do
  curl -s --noproxy '*' -m 3 -o /dev/null "http://127.0.0.1:$PORT/v1/models" && break
  sleep 1
done

c200=0; c429=0; c500=0; other=0
first429=""
for i in $(seq 1 "$N"); do
  out=$(curl -s --noproxy '*' -m 30 -w '\n%{http_code}' "http://127.0.0.1:$PORT/v1/chat/completions" \
    -H 'Content-Type: application/json' \
    -d '{"model":"grok-4.7","messages":[{"role":"user","content":"hi"}],"max_tokens":4}')
  code=$(echo "$out" | tail -1)
  body=$(echo "$out" | head -c 200)
  case "$code" in
    200) c200=$((c200+1));;
    429) c429=$((c429+1)); if [[ -z "$first429" ]]; then first429="$body"; fi;;
    500) c500=$((c500+1));;
    *) other=$((other+1));;
  esac
  sleep 1.2
done

echo "N=$N  200=$c200  429=$c429  500=$c500  other=$other"
echo "first 429 body: $first429"
echo "gateway-log 429 lines: $(grep -c 'statusCode":429' /tmp/rl-$PORT.log)"
echo "catalog fetch failures: $(grep -c 'failed to fetch Cursor model catalog' /tmp/rl-$PORT.log)"
kill $PID 2>/dev/null
