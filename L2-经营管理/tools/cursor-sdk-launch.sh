#!/usr/bin/env bash
# Launcher for the Cursor SDK gateway (45202).
#
# The unit used to hard-code HTTPS_PROXY=<windows host>:7890. When that proxy
# dies, every outbound call — including GET /v1/models — dies with it
# ("503 Network request failed" / 20s timeouts). Probe the proxy first and only
# advertise it when it actually accepts a TCP connection; otherwise run direct,
# which keeps the in-plan Cursor pool (grok/composer/kimi/glm) reachable.
set -euo pipefail

PROXY_HOST="${CURSOR_PROXY_HOST:-172.28.16.1}"
PROXY_PORT="${CURSOR_PROXY_PORT:-7890}"
APP_DIR="${CURSOR_SDK_DIR:-/home/cx/.local/share/cursor-openai-gateway}"

# 2026-11-08 (TSK-DEL-20261108-PROXY-GUARD): PROXY_MODE semantics.
#   auto   (default): probe fails → fall back to direct (in-plan pool
#                     grok/composer/kimi still works — this is correct).
#   always (proxy pool): probe fails → exit non-zero. systemd Restart
#                        retries, the FATAL line stays in the journal as the
#                        alert. Silent direct egress was the bug: frontier
#                        models (claude/gpt/gemini) 500 while health looked
#                        fine and nobody knew the proxy pool was degraded.
#   direct (fixed direct pool): skip the proxy probe entirely and never
#                        export proxy env. Architecture ruling 2026-11-09
#                        (VP dispatch on PROXY-GUARD): 直连池=in-plan 模型
#                        (grok/composer/kimi/glm) 固定直连，不压在抖动代理上；
#                        高级池(45203)=always 固定走代理。
PROXY_MODE="${CURSOR_SDK_PROXY_MODE:-auto}"
echo "[cursor-sdk] mode: PROXY_MODE=$PROXY_MODE"

# Probe at the APPLICATION layer, not just TCP: a running proxy client with a
# dead upstream still accepts connections (observed: port open, every request
# fails). A 6s HEAD to the Cursor API through the proxy is the real test.
PROBE_URL="${CURSOR_PROXY_PROBE_URL:-https://cursor.com}"
if [[ "$PROXY_MODE" == "direct" ]]; then
  # 2026-11-09 (VP dispatch, PROXY-GUARD 根治单): 直连池固定直连档。
  # Skip the proxy probe entirely and ignore CURSOR_PROXY — the in-plan pool
  # must never ride on the flapping proxy. No proxy env is exported below.
  proxy=""
  echo "[cursor-sdk] PROXY_MODE=direct → running direct (fixed); proxy probe skipped"
elif [[ -n "${CURSOR_PROXY:-}" ]]; then
  proxy="$CURSOR_PROXY"
else
  candidate="http://${PROXY_HOST}:${PROXY_PORT}"
  # 2026-11-08: probe window 6s→15s. The Windows-host Clash egress is currently
  # slow/flaky (3.7–5.1s per request, occasional >20s stalls). With a 6s window the
  # probe failed at service start (Oct 31) and the service silently stayed on
  # mainland direct egress → Cursor region-blocks Anthropic (claude) with
  # "This model provider is not supported in your region" while grok/composer work.
  # timeout-killed curl can leave a partial/duplicated code ("000000"); normalize.
  code="$(timeout 20 curl -s -o /dev/null -w '%{http_code}' -x "$candidate" -m 15 "$PROBE_URL" 2>/dev/null || true)"
  case "$code" in [23]*) ;; *) code="000" ;; esac
  if [[ "$code" =~ ^[23] ]]; then
    proxy="$candidate"
    echo "[cursor-sdk] proxy probe: HTTP $code → using $candidate"
  else
    if [[ "$PROXY_MODE" == "always" ]]; then
      echo "[cursor-sdk] FATAL: PROXY_MODE=always but proxy probe failed (HTTP $code via $candidate) → exiting non-zero; systemd Restart will retry and the journal line is the alert. Refusing silent direct egress." >&2
      exit 1
    fi
    proxy=""
    echo "[cursor-sdk] proxy probe: HTTP $code → proxy unusable, running direct (PROXY_MODE=$PROXY_MODE)"
  fi
fi

if [[ -n "$proxy" ]]; then
  export HTTPS_PROXY="$proxy" HTTP_PROXY="$proxy" ALL_PROXY="$proxy" NODE_USE_ENV_PROXY=1
  echo "[cursor-sdk] proxy: $proxy"
else
  unset HTTPS_PROXY HTTP_PROXY ALL_PROXY NODE_USE_ENV_PROXY || true
  echo "[cursor-sdk] proxy: (none — direct, in-plan pool only)"
fi

cd "$APP_DIR"

# HTTP/1 preload (approved by the president, 2026-10-15): the official SDK's
# agent stream defaults to HTTP/2 and ignores HTTPS_PROXY/ALL_PROXY, so
# frontier models (claude/gpt/gemini) are rejected with
# "This model provider is not supported in your region" even when a US-egress
# proxy is configured. Preloading configureCursorSdk({local:{useHttp1ForAgent:true}})
# makes the agent stream honour the env proxy.
# Rollback: set CURSOR_SDK_PRELOAD="" (or delete the file) and restart.
SDK_PRELOAD="${CURSOR_SDK_PRELOAD:-/home/cx/dptest/tools/cursor-sdk-h1-preload.cjs}"
if [[ -n "$SDK_PRELOAD" && -f "$SDK_PRELOAD" ]]; then
  exec /usr/bin/node -r "$SDK_PRELOAD" "$APP_DIR/dist/index.js"
else
  exec /usr/bin/node "$APP_DIR/dist/index.js"
fi
