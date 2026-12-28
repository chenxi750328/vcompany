#!/bin/bash
# 对比 Strata Flash-Next 在 max-context=262144(256K) 与 196608(192K) 下的内存/显存占用
# 结论来源：引擎启动日志的 “KV streaming: ... in X GiB of pinned RAM” + “MiB of VRAM free”
set -u
DIR=/mnt/h/runbook
OUT=$DIR/strata-ctx-192k-compare.txt
SRC=/home/cx/src/Strata/strata-q2_0.json
CFG192=/mnt/h/runbook/strata-192k.json
PORT=8080
PS=/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe

log() { echo "$*" | tee -a "$OUT"; }
gpu() { timeout 40 $PS -NoLogo -NoProfile -NonInteractive -Command "& 'C:/Windows/System32/nvidia-smi.exe' --query-gpu=memory.used,memory.free --format=csv,noheader" 2>/dev/null | tr -d '\r'; }
mem() { free -m | awk 'NR==2{printf "RAM used=%d MiB cached=%d MiB", $3, $6}'; }
stop_strata() {
  pkill -f "/home/cx/src/Strata/serve/server.py" 2>/dev/null
  pkill -f "/home/cx/src/Strata/engine/strata" 2>/dev/null
  sleep 6
}
start_with() {   # $1 = config path
  ( cd /home/cx/src/Strata && setsid nohup /home/cx/src/Strata/.venv/bin/python \
      /home/cx/src/Strata/serve/server.py --engine strata --config "$1" --port $PORT \
      >> "$2" 2>&1 < /dev/null & )
  for i in $(seq 1 20); do
    sleep 10
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 http://127.0.0.1:$PORT/v1/models 2>/dev/null)
    [ "$code" = "200" ] && { echo "ready_after=$((i*10))s"; return 0; }
  done
  echo "NOT_READY"; return 1
}
kvline() { grep -a "KV streaming:" "$1" 2>/dev/null | tail -1; }
vramfree() { grep -a "MiB of VRAM free with everything loaded" "$1" 2>/dev/null | tail -1; }

log "=== Strata 上下文 256K vs 192K 占用对比  $(date '+%F %H:%M') ==="
log ""
log "--- 基准：当前运行实例（256K, 来自 strata-q2_0.json）---"
log "  GPU: $(gpu)   $(mem)"
log "  $(kvline /home/cx/src/Strata/strata-q2_0.log)"
log "  $(vramfree /home/cx/src/Strata/strata-q2_0.log)"

# 生成 192K 配置
python3 - "$SRC" "$CFG192" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
args = d.get('args', [])
if '--max-context' in args:
    args[args.index('--max-context') + 1] = '196608'
else:
    args += ['--max-context', '196608']
d['args'] = args
json.dump(d, open(sys.argv[2], 'w'), indent=1)
print("  已生成 192K 配置:", sys.argv[2])
PY

log ""
log "--- 切换：停止 256K 实例，以 192K 启动 ---"
stop_strata
LOG192=/mnt/h/runbook/strata-192k-run.log
: > "$LOG192"
R=$(start_with "$CFG192" "$LOG192")
log "  192K 启动: $R"
sleep 5
log "  GPU: $(gpu)   $(mem)"
log "  $(kvline "$LOG192")"
log "  $(vramfree "$LOG192")"
log "  $(grep -a 'ready: http' "$LOG192" | tail -1)"

log ""
log "--- 恢复：停止 192K，重启原始 256K 实例 ---"
stop_strata
LOG256=/mnt/h/runbook/strata-256k-restore.log
: > "$LOG256"
R=$(start_with "$SRC" "$LOG256")
log "  256K 恢复: $R"
sleep 5
log "  GPU: $(gpu)   $(mem)"
log "  $(kvline "$LOG256")"
log "  $(vramfree "$LOG256")"
log ""
log "=== 对比结束 ==="
