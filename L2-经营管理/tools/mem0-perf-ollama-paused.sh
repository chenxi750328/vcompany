#!/usr/bin/env bash
# TSK-DEL-0341 算法指标复跑脚本：**暂时暂停 ollama**，同查询重复 20 次，出 /search p95 与 CPU/次。
# 用途：把「算法变好」与「机器更闲」分开。ollama 停/启需人工确认（会短暂影响使用本地大模型的席位）。
# 用法: bash tools/mem0-perf-ollama-paused.sh --n 20 [--no-stop]
set -uo pipefail
cd /home/cx/dptest || exit 2
N=20; STOP=1
while [[ $# -gt 0 ]]; do
  case "$1" in
    --n) N="$2"; shift 2 ;;
    --no-stop) STOP=0; shift ;;
    *) echo "未知参数 $1"; exit 2 ;;
  esac
done

log(){ echo "[$(date +%H:%M:%S)] $*"; }
# ollama 是系统级 unit（停它要 sudo）。这里用 SIGSTOP 暂停 llama-server 进程实现「暂停占核」，
# 退出时 SIGCONT 恢复（trap 保证）；不改任何配置、不重启服务。
PIDS=$(pgrep -x llama-server | tr "\n" " ")
_resume_ollama() {
  local rc=$?
  for p in $PIDS; do kill -CONT "$p" 2>/dev/null && echo "[$(date +%H:%M:%S)] 已恢复 llama-server pid=$p"; done
  sleep 1
  local st; st=$(systemctl is-active ollama.service 2>/dev/null || echo unknown)
  echo "[$(date +%H:%M:%S)] ollama.service=$st | 运行中 llama-server 进程数=$(pgrep -x llama-server | wc -l)"
  exit $rc
}
if [[ $STOP -eq 1 && -n "${PIDS// /}" ]]; then
  log "暂停 ollama 推理进程（SIGSTOP）：$PIDS"
  for p in $PIDS; do kill -STOP "$p" 2>/dev/null || log "SIGSTOP $p 失败（可能非本用户）"; done
  trap _resume_ollama EXIT INT TERM
else
  log "不暂停 ollama（STOP=$STOP, pids=${PIDS:-未找到}）"
fi

log "跑 $N 次：/list + /search（含 CPU/次 指标）"
python3 tools/mem0-perf-repro.py --n "$N" --timeout 60 \
  --out "reports/evidence/mem0-perf-ollama-paused-$(date +%Y%m%d-%H%M%S).json"
