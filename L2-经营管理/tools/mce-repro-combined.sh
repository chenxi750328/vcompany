#!/bin/bash
# MCE 组合条件受控复现（对齐 2026-10-06 12:06 崩溃画像）
#   画像：WSL 36GB RAM 打满（33.8GB 页缓存 + 13.7GB 换出）→ 同时启动 Strata（GPU 专家缓存填充）→ CPU 负载
# 目的：判定 MCE 是否由「内存子系统压力 + GPU DMA + CPU 瞬态」的组合触发。
# 日志写 H 盘（崩溃/重启后仍可读）。采样器另由 Windows 侧每 5 秒记录温度/频率/功耗。
set -u
DIR=/mnt/h/runbook/mce-repro
LOG=$DIR/driver.log
mkdir -p "$DIR"
log() { echo "$(date '+%m-%d %H:%M:%S') $*" >> "$LOG"; }
panics() { ls /mnt/h/wsl-crashes/kernel-panic-*.txt 2>/dev/null | wc -l; }
mem() { free -g | awk 'NR==2{printf "used=%sG cache=%sG avail=%sG", $3, $6, $7}'; }
swp() { free -g | awk 'NR==3{printf "%sG", $3}'; }

log "=== combined repro START | panic files before: $(panics) | $(mem) swap=$(swp) ==="

# ---------- Phase 1: 页缓存压力（读 ~25GB 文件）----------
log "phase1: page-cache fill (read large files)"
TOTAL=0
for f in $(ls -S /home/cx/.ollama/models/blobs/* 2>/dev/null | head -4) \
         $(ls -S /home/cx/strata-data/models/Q2_0/*.gguf 2>/dev/null | head -2); do
  [ -f "$f" ] || continue
  dd if="$f" of=/dev/null bs=16M status=none 2>/dev/null
  TOTAL=$((TOTAL + $(stat -c %s "$f" 2>/dev/null || echo 0)))
  log "  read $(basename "$f") → cumulative $((TOTAL/1073741824)) GB"
done
log "phase1 done: $(mem) swap=$(swp)"

# ---------- Phase 2: 匿名内存压力（强制换页，保留 4 分钟）----------
log "phase2: anon alloc 12GB + touch (forces swap)"
python3 - "$DIR" <<'PY' &
import mmap, sys, time, os
size = 12 * 1024 * 1024 * 1024
open('/tmp/anon-holder.pid', 'w').write(str(os.getpid()))
try:
    m = mmap.mmap(-1, size)
    for i in range(0, size, 4096):
        m[i] = 1
    open(sys.argv[1] + '/anon-status.txt', 'w').write('allocated 12GB, touched, holding\n')
    time.sleep(300)
except Exception as exc:
    open(sys.argv[1] + '/anon-status.txt', 'w').write(f'anon failed: {exc}\n')
PY
ANON=$!
sleep 45
log "phase2 done: $(mem) swap=$(swp)"

# ---------- Phase 3: 在压力保持下重启 Strata（GPU 专家缓存填充）----------
log "phase3: restart Strata under pressure"
pkill -f "/home/cx/src/Strata/serve/server.py" 2>/dev/null
pkill -f "/home/cx/src/Strata/engine/strata" 2>/dev/null
sleep 5

# ---------- Phase 4: 边启动边加 CPU 负载 ----------
log "phase4: CPU load (16 busy loops, 150s) while Strata warms up"
for i in $(seq 1 16); do timeout 150 bash -c 'while :; do :; done' & done
( cd /home/cx/src/Strata && setsid nohup sh ./run-q2_0.sh >> strata-q2_0.log 2>&1 < /dev/null & )

ready=0
for i in $(seq 1 18); do
  sleep 10
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 http://127.0.0.1:8080/v1/models 2>/dev/null)
  log "  t+$((i*10))s strata_http=$code $(mem) swap=$(swp)"
  if [ "$code" = "200" ]; then ready=1; break; fi
done
log "phase4 done: ready=$ready panic files now: $(panics) $(mem) swap=$(swp)"

# ---------- Phase 5: 保持压力再跑推理，然后释放 ----------
if [ "$ready" = "1" ]; then
  curl -s --max-time 180 http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' \
    -d '{"model":"qwen3.8-flash-next-q2_0","messages":[{"role":"user","content":"组合压力下的推理测试：请论述内存压力对 GPU 推理的影响。"}],"max_tokens":400}' \
    -o /tmp/combined-infer.json 2>/dev/null
  log "inference done: $(python3 -c "
import json
try:
    u=json.load(open('/tmp/combined-infer.json')).get('usage',{})
    print(f\"in={u.get('prompt_tokens')} out={u.get('completion_tokens')}\")
except Exception: print('no-response')
" 2>/dev/null)"
fi
log "phase5: holding 60s then releasing pressure"
sleep 60
kill "$ANON" 2>/dev/null
sleep 10
log "=== combined repro END | panic files after: $(panics) | $(mem) swap=$(swp) ==="
