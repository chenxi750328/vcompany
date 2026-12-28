#!/bin/bash
# 2026-11-19 CTO：串行执行 —— ① DSH 配置应用（0363 + 陈方筑 preset）② 代理重启加载新代码 ③ 0364 T5 摘流实测
# 全程只在空闲窗口动作，日志 /home/cx/dptest/reports/evidence/chain-$(date +%H%M%S).log
set -u
LOG=/home/cx/dptest/reports/evidence/chain-$(date +%Y%m%d-%H%M%S).log
CFG=/tmp/cfg-0363-plus-preset.yml
PROXY=/home/cx/dptest/tools/proxy-safe-restart.sh
log(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
idle(){ # 返回 0 = 空闲
  local infl done_ recent
  infl=$(journalctl --user -u llm-proxy --since "60 seconds ago" --no-pager 2>/dev/null | grep -c "\[lane\] request")
  done_=$(journalctl --user -u llm-proxy --since "60 seconds ago" --no-pager 2>/dev/null | grep -c "save prev")
  recent=$(find /home/cx/.dsh-02/sessions -name 'session.v4.jsonl.zstd' -mmin -1 2>/dev/null | wc -l)
  log "  空闲检查：在途=$((infl-done_)) 活跃会话=$recent"
  [ $((infl-done_)) -le 0 ] && [ "$recent" -eq 0 ]
}
wait_idle(){ # $1=最多等待分钟
  local n=$(( $1 * 2 ))
  for i in $(seq 1 $n); do idle && return 0; sleep 30; done
  return 4
}

log "① 等空闲窗口应用 DSH 配置（最多 60 分钟）"
if ! wait_idle 60; then log "  超时未拿到空闲，终止（配置未应用）"; exit 4; fi
bash /home/cx/dptest/tools/dsh-config-apply.sh "$CFG" >>"$LOG" 2>&1
RC=$?; log "  闸门退出码=$RC"
[ $RC -ne 0 ] && { log "  配置应用失败，终止"; exit $RC; }
sleep 8
log "  服务=$(systemctl --user is-active dsh-02-web.service) NRestarts=$(systemctl --user show -p NRestarts --value dsh-02-web.service)"
log "  生效校验：chenfangzhu preset=$(grep -c 'id: vcompany-chenfangzhu$' /home/cx/.dsh-02/profiles/web/cordis.patch.yml) openrouter reasoningEfforts=$(grep -A4 'openrouter/free' /home/cx/.dsh-02/profiles/web/cordis.patch.yml | grep -c reasoningEfforts)"

log "② 等空闲窗口重启代理（加载 proxy.py 新代码：1800s 超时 + /drain）"
if ! wait_idle 30; then log "  超时未拿到空闲，跳过代理重启"; exit 5; fi
systemctl --user restart llm-proxy.service >>"$LOG" 2>&1
sleep 3
log "  代理=$(systemctl --user is-active llm-proxy.service) 健康=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:8310/health)"
log "  生效值：$(systemctl --user show -p Environment llm-proxy.service | tr ' ' '\n' | grep -E 'MAX_INFLIGHT|PROXY_UPSTREAM' | tr '\n' ' ')"

log "③ 0364 T5 摘流实测"
log "  T2 无在途 check-only：" ; bash "$PROXY" --check-only >>"$LOG" 2>&1; log "    rc=$?"
log "  T5 真摘流重启（POST /drain → 等 inflight 归零 → restart）："
bash "$PROXY" >>"$LOG" 2>&1; log "    rc=$?"
sleep 3
log "  T2' 重启后 check-only：" ; bash "$PROXY" --check-only >>"$LOG" 2>&1; log "    rc=$?"
log "  代理=$(systemctl --user is-active llm-proxy.service) 健康=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:8310/health)"
log "  落痕：$(tail -3 /home/cx/dptest/reports/evidence/proxy-safe-restart.jsonl 2>/dev/null | tr '\n' '|' | cut -c1-300)"
log "完成。日志=$LOG"
