#!/usr/bin/env bash
# A/B verification of the SDK frontier fix.
#   A = no preload (HTTP/2 default)  -> expect region error
#   B = preload (useHttp1ForAgent)   -> expect success
# Temp ports only; never touches 45202.
set -uo pipefail

APP_DIR=/home/cx/.local/share/cursor-openai-gateway
PRELOAD=/home/cx/dptest/tools/cursor-sdk-h1-preload.cjs
PROXY=http://172.28.16.1:7890
KEY="$(python3 -c "import json;print(json.load(open('/home/cx/.config/cursor/auth.json'))['apiKey'])")"

MODEL="${1:-claude-opus-5-5}"
PROMPT="只回两个字：可用"

start() { # port, preload_flag, use_proxy
  local port="$1" preload="$2" useproxy="$3"
  # NOTE: env must be EXPORTED (or given as a command prefix) — a bare shell
  # assignment is invisible to the node child, which silently makes the test
  # run direct and every frontier model report a region error.
  local prox=(HTTPS_PROXY="$PROXY" HTTP_PROXY="$PROXY" ALL_PROXY="$PROXY" NODE_USE_ENV_PROXY=1)
  [[ "$useproxy" == "yes" ]] || prox=()
  if [[ "$preload" == "yes" ]]; then
    env "${prox[@]}" PORT="$port" HOST=127.0.0.1 CURSOR_API_KEY="$KEY" \
      node -r "$PRELOAD" "$APP_DIR/dist/index.js" >/tmp/sdk-ab-$port.log 2>&1 &
  else
    env "${prox[@]}" PORT="$port" HOST=127.0.0.1 CURSOR_API_KEY="$KEY" \
      node "$APP_DIR/dist/index.js" >/tmp/sdk-ab-$port.log 2>&1 &
  fi
  echo $!
}

probe() { # port label
  local port="$1" label="$2"
  printf '%s\n' "--- $label ---"
  curl -s --noproxy '*' -m 150 "http://127.0.0.1:$port/v1/chat/completions" \
    -H 'Content-Type: application/json' \
    -d "{\"model\":\"$MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"$PROMPT\"}]}" \
    | head -c 300
  echo
}

pA=$(start 45310 no  yes)
pB=$(start 45311 yes yes)

for p in 45310 45311; do
  for i in $(seq 1 40); do
    curl -s -m 3 -o /dev/null "http://127.0.0.1:$p/v1/models" && break
    sleep 1
  done
done

probe 45310 "A: 无预加载(HTTP/2) + 代理env"
probe 45311 "B: 预加载(useHttp1ForAgent) + 代理env"

kill "$pA" "$pB" 2>/dev/null
echo "temp pids: $pA $pB (killed)"
