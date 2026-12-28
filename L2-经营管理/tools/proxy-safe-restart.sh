#!/bin/bash
# 2026-11-19 TSK-DEL-0364：安全重启 llm-proxy（产品化）
# 背景：10:02-10:17 连重启 8 次，打断在跑 turn（AP 会话 10:03:15 TRANSPORT "Connection error."）。
# 口径：
#   ① 重启前检查在途：优先读代理内部 inflight 计数（GET /api/status），辅以近 60s 请求/完成差；
#   ② 优雅摘流：POST /drain 停接新请求（新请求 503 type=draining）→ 轮询 inflight 归零（MAX_WAIT_SEC）→ 再重启；
#   ③ 有在途且摘流等待超时 → REFUSE（除非 FORCE=1）；
#   ④ 全程落痕 reports/evidence/proxy-safe-restart.jsonl。
# 用法：
#   tools/proxy-safe-restart.sh --check-only    # 只判定（0=可重启 / 3=有在途拒绝）
#   tools/proxy-safe-restart.sh                 # 摘流→等在途归零→重启
#   tools/proxy-safe-restart.sh --drain-only    # 只摘流+等待（演练，不重启）
#   tools/proxy-safe-restart.sh --undrain       # 取消摘流
set -u
STATUS_URL="${PROXY_STATUS_URL:-http://127.0.0.1:8310/api/status}"
BASE_URL="${STATUS_URL%/api/status}"
UNIT="${PROXY_UNIT:-llm-proxy.service}"
MAX_WAIT="${MAX_WAIT_SEC:-300}"
POLL="${POLL_SEC:-5}"
LOG="${PROXY_RESTART_LOG:-/home/cx/dptest/reports/evidence/proxy-safe-restart.jsonl}"
MODE="restart"
case "${1:-}" in
  --check-only) MODE="check" ;;
  --drain-only) MODE="drain" ;;
  --undrain) MODE="undrain" ;;
  --help|-h) sed -n '2,15p' "$0"; exit 0 ;;
  "") MODE="restart" ;;
  *) echo "未知参数: $1" >&2; exit 2 ;;
esac

say(){ echo "[$(date '+%F %T')] $*"; }
log(){ mkdir -p "$(dirname "$LOG")"; printf '%s\n' "$1" >> "$LOG"; }
ts(){ date '+%Y-%m-%dT%H:%M:%S%z'; }

inflight_now(){ python3 - "$STATUS_URL" <<'PY'
import json, sys, urllib.request
try:
    with urllib.request.urlopen(sys.argv[1], timeout=4) as r:
        d = json.load(r)
    i = d.get("inflight") or {}
    print(int(i.get("inflight", 0)), int(i.get("waiting", 0)), int(i.get("max", 0)))
except Exception:
    print(-1, 0, 0)
PY
}

post_proxy(){ local c; c=$(curl -s -m 4 -X POST "$BASE_URL$1" -o /dev/null -w '%{http_code}' 2>/dev/null); echo "${c:-000}"; }

journal_net(){
  local jin jdone
  jin=$(journalctl --user -u "$UNIT" --since "60 seconds ago" --no-pager 2>/dev/null | grep -c '\[lane\] request' || true)
  jdone=$(journalctl --user -u "$UNIT" --since "60 seconds ago" --no-pager 2>/dev/null | grep -c 'save prev' || true)
  echo $(( ${jin:-0} - ${jdone:-0} ))
}

if [ "$MODE" = "undrain" ]; then
  code=$(post_proxy /undrain)
  say "undrain HTTP=$code"
  log "{\"ts\":\"$(ts)\",\"action\":\"undrain\",\"http\":\"$code\",\"unit\":\"$UNIT\"}"
  [ "$code" = "200" ] || exit 3
  exit 0
fi

read -r INFL WAIT MAX <<<"$(inflight_now)"
JNET=$(journal_net)
say "mode=$MODE unit=$UNIT inflight=$INFL waiting=$WAIT max=$MAX journal_net=$JNET"
if [ "$INFL" -lt 0 ]; then
  say "WARN: 读不到 /api/status（代理未起？）——按 journal 判定"
fi

# ① 有在途：check 模式直接拒绝；restart/drain 模式先摘流再等
if [ "$MODE" = "check" ]; then
  if [ "$INFL" -gt 0 ] || [ "$JNET" -gt 0 ]; then
    say "REFUSE: 有在途（inflight=$INFL journal_net=$JNET）——预计可重启：等当前在途/排队自然结束（最多 ${MAX_WAIT}s）"
    log "{\"ts\":\"$(ts)\",\"action\":\"refuse\",\"mode\":\"check\",\"inflight\":$INFL,\"journal_net\":$JNET,\"unit\":\"$UNIT\"}"
    exit 3
  fi
  say "PROCEED: 无在途，可安全重启"
  log "{\"ts\":\"$(ts)\",\"action\":\"proceed\",\"mode\":\"check\",\"inflight\":$INFL,\"journal_net\":$JNET,\"unit\":\"$UNIT\"}"
  exit 0
fi

# ② 优雅摘流
drain_ok=0
code=$(post_proxy /drain)
if [ "$code" = "200" ]; then
  drain_ok=1
  say "已摘流（/drain HTTP=200）：新请求将 503 type=draining"
else
  say "WARN: /drain 不可用（HTTP=$code）→ 退回「只等在途归零」模式（新请求仍可能进入窗口）"
fi

# ③ 等 inflight 归零
deadline=$(( $(date +%s) + MAX_WAIT ))
while :; do
  read -r I W M <<<"$(inflight_now)"
  if [ "$I" -eq 0 ] && [ "$W" -eq 0 ]; then
    break
  fi
  if [ "$(date +%s)" -ge "$deadline" ]; then
    say "REFUSE: 摘流等待超时 ${MAX_WAIT}s（inflight=$I waiting=$W）；FORCE=1 可强推"
    log "{\"ts\":\"$(ts)\",\"action\":\"refuse\",\"mode\":\"$MODE\",\"reason\":\"drain_timeout\",\"inflight\":$I,\"waiting\":$W,\"unit\":\"$UNIT\"}"
    [ "${FORCE:-0}" = "1" ] || { [ "$drain_ok" = "1" ] && post_proxy /undrain >/dev/null; exit 3; }
    break
  fi
  sleep "$POLL"
done
say "在途已归零（摘流=$drain_ok）"

if [ "$MODE" = "drain" ]; then
  log "{\"ts\":\"$(ts)\",\"action\":\"drain_only_done\",\"drain_ok\":$drain_ok,\"unit\":\"$UNIT\"}"
  say "drain-only 完成（未重启）；如需恢复接流：$0 --undrain"
  exit 0
fi

# ④ 重启 + 健康
systemctl --user restart "$UNIT"
rc=$?
sleep 2
active=$(systemctl --user is-active "$UNIT" 2>/dev/null)
say "restart rc=$rc active=$active"
log "{\"ts\":\"$(ts)\",\"action\":\"restart\",\"rc\":$rc,\"active\":\"$active\",\"drain_ok\":$drain_ok,\"inflight_before\":$INFL,\"unit\":\"$UNIT\"}"
[ "$rc" = "0" ] && [ "$active" = "active" ] || exit 3
exit 0
