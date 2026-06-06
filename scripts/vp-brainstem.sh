#!/bin/bash
# VP 脑干 — vcompany 阶段感知（零 TOKEN，不唤醒聊天窗）
set -euo pipefail

VC=/home/cx/vcompany
WS=/root/.openclaw/workspace
LOG="$VC/data/vp-brainstem.log"
INBOX="$WS/vcompany-inbox"
STATE="$VC/data/.vp-stem-state"
mkdir -p "$VC/data" "$INBOX"

log() { echo "[$(date +%H:%M:%S)] $1" >> "$LOG"; }

plan_file() {
  if [ -f "$VC/DAILY-PLAN-TODAY.md" ]; then
    echo "$VC/DAILY-PLAN-TODAY.md"
    return
  fi
  find "$VC/docs/04-ops/日计划" -maxdepth 1 -type f -name '*.md' -printf '%p\n' 2>/dev/null \
    | sort | tail -1 || true
}

plan_status() {
  local f
  f=$(plan_file)
  [ -z "$f" ] && { echo "none"; return; }
  grep -m1 '^\- \*\*状态\*\*:' "$f" 2>/dev/null | sed 's/.*: *//' | tr -d ' ' || echo "unknown"
}

log "VP 脑干启动 vcompany"

while true; do
  PLAN_BN=$(plan_file | xargs -r basename)
  PSTAT=$(plan_status)
  GW=$(systemctl --system is-active openclaw-gateway 2>/dev/null | tr -d '\n' || echo unknown)
  # Normalize: "activating" → "active" (transient restart state, gateway is alive)
  case "$GW" in activating*) GW="active" ;; esac
  # Fallback: if systemctl says not active, health-check 18789 anyway
  if [ "$GW" != "active" ]; then
    curl -s -m 2 http://127.0.0.1:18789/health 2>/dev/null | grep -q '"ok":true' && GW="active"
  fi
  OLLAMA=$(curl -s -m 3 http://127.0.0.1:11434/api/tags 2>/dev/null | grep -c models || echo 0)
  CHARTER=0
  [ -f "$VC/docs/03-ipd/TB-001-charter.md" ] && CHARTER=1
  [ -f "$INBOX/TB-001-charter.md" ] && CHARTER=2
  VC_MTIME=$(find "$VC/docs" -type f -printf '%T@\n' 2>/dev/null | sort -n | tail -1 | cut -d. -f1)
  VC_MTIME=${VC_MTIME:-0}

  DEBATE_QUEUE="$VC/data/vp-debate-queue.jsonl"
  PLAN_BN="$PLAN_BN" PSTAT="$PSTAT" GW="$GW" OLLAMA="$OLLAMA" CHARTER="$CHARTER" VC_MTIME="$VC_MTIME" \
  DEBATE_QUEUE="$DEBATE_QUEUE" \
  python3 -c "
import json, os
from datetime import datetime, timezone
from pathlib import Path

def debate_queue_summary(path: str) -> dict:
    p = Path(path)
    pending = 0
    next_id = None
    next_topic = None
    if p.is_file():
        for line in p.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get('status') == 'pending':
                pending += 1
                if next_id is None:
                    next_id = e.get('id')
                    next_topic = (e.get('topic') or '')[:120]
    return {'pending': pending, 'next_id': next_id, 'next_topic': next_topic}

dq = debate_queue_summary(os.environ.get('DEBATE_QUEUE', ''))
o = {
  'ts': datetime.now(timezone.utc).astimezone().isoformat(),
  'plan_file': os.environ.get('PLAN_BN', ''),
  'plan_status': os.environ.get('PSTAT', ''),
  'gateway': os.environ.get('GW', ''),
  'ollama_ok': int(os.environ.get('OLLAMA', '0') or 0),
  'charter_vcompany': int(os.environ.get('CHARTER', '0') or 0) >= 1,
  'charter_inbox': int(os.environ.get('CHARTER', '0') or 0) >= 2,
  'vcompany_docs_mtime': int(os.environ.get('VC_MTIME', '0') or 0),
  'debate_queue': dq,
}
open('$STATE', 'w').write(json.dumps(o, ensure_ascii=False))
"

  # 日计划「已批」只记一次，不反复写 wake（避免 stop 链烧 TOKEN）
  SEEN="$VC/data/.vp-plan-approved-seen-$(date +%Y%m%d)"
  H=$(date +%H)
  if [ "$PSTAT" = "已批" ] && [ ! -f "$SEEN" ]; then
    if [ "$H" -ge 12 ] && [ "$H" -lt 14 ]; then
      log "SKIP wake: 总裁休息 12-14"
    else
      touch "$SEEN"
      log "PLAN_APPROVED seen (wake 交由小脑 plan_newly_approved 一次)"
    fi
  fi

  sleep 900
done
