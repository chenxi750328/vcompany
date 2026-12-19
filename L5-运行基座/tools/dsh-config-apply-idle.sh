#!/bin/bash
# 空闲窗口应用 DSH 配置（陈小九 2026-11-19）
# 为什么：改配置必须重启 3081，会打断所有在跑会话（今天已因在途重启打断过 AP）。
# 做法：等到「无在途 27B 请求 + 近 60s 无会话写入」，再走闸门应用。
set -u
CFG="${1:?用法: $0 <新配置文件>}"
MAX_WAIT_MIN="${2:-60}"
LOG=/home/cx/dptest/reports/evidence/config-apply-idle-$(date +%Y%m%d-%H%M%S).log
SESS_ROOT="$HOME/.dsh-02/sessions"
log(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
log "等待空闲窗口，最多 ${MAX_WAIT_MIN} 分钟；配置=$CFG"
for i in $(seq 1 $((MAX_WAIT_MIN*2))); do
  INFLIGHT=$(journalctl --user -u llm-proxy --since "60 seconds ago" --no-pager 2>/dev/null | grep -c "\[lane\] request")
  DONE=$(journalctl --user -u llm-proxy --since "60 seconds ago" --no-pager 2>/dev/null | grep -c "save prev")
  NET=$((INFLIGHT-DONE)); [ "$NET" -lt 0 ] && NET=0
  RECENT=$(find "$SESS_ROOT" -name 'session.v4.jsonl.zstd' -mmin -1 2>/dev/null | wc -l)
  if [ "$NET" -eq 0 ] && [ "$RECENT" -eq 0 ]; then
    log "空闲确认（在途=$NET，近60s活跃会话=$RECENT）→ 应用配置"
    bash /home/cx/dptest/tools/dsh-config-apply.sh "$CFG" >>"$LOG" 2>&1
    RC=$?
    log "闸门退出码=$RC"
    if [ $RC -eq 0 ]; then
      sleep 5
      log "服务状态=$(systemctl --user is-active dsh-02-web.service) NRestarts=$(systemctl --user show -p NRestarts --value dsh-02-web.service)"
    fi
    exit $RC
  fi
  [ $((i % 10)) -eq 0 ] && log "仍在等待：在途=$NET 活跃会话=$RECENT"
  sleep 30
done
log "超时未拿到空闲窗口，未应用（配置仍待应用）"
exit 4
