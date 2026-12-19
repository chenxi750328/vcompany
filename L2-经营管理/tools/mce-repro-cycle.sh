#!/bin/bash
# MCE 受控复现循环：停止 Strata → 重启（GPU 专家缓存填充，两次崩溃都发生在此时）→ 首次推理
# 采样器在 Windows 侧每 5 秒记录温度/频率/功耗，日志写在 F/Windows 侧以免崩溃丢失。
LOG=/mnt/c/Users/chenx/Downloads/mce-repro.log
CYC=${1:-3}
STRATA_DIR=/home/cx/src/Strata

for c in $(seq 1 "$CYC"); do
  echo "$(date +%H:%M:%S) [WSL] === cycle $c: stopping Strata ===" >> "$LOG"
  pkill -f "$STRATA_DIR/serve/server.py" 2>/dev/null
  pkill -f "$STRATA_DIR/engine/strata" 2>/dev/null
  sleep 5

  echo "$(date +%H:%M:%S) [WSL] === cycle $c: starting Strata (VRAM expert-cache fill) ===" >> "$LOG"
  ( cd "$STRATA_DIR" && setsid nohup sh ./run-q2_0.sh >> strata-q2_0.log 2>&1 < /dev/null & )

  ready=0
  for i in $(seq 1 15); do
    sleep 10
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 http://127.0.0.1:8080/v1/models 2>/dev/null)
    if [ "$code" = "200" ]; then
      echo "$(date +%H:%M:%S) [WSL] cycle $c ready after $((i*10))s" >> "$LOG"
      ready=1
      break
    fi
  done

  if [ "$ready" = "0" ]; then
    echo "$(date +%H:%M:%S) [WSL] cycle $c NOT READY after 150s" >> "$LOG"
    continue
  fi

  echo "$(date +%H:%M:%S) [WSL] === cycle $c: first inference ===" >> "$LOG"
  curl -s --max-time 150 http://127.0.0.1:8080/v1/chat/completions \
    -H 'Content-Type: application/json' \
    -d '{"model":"qwen3.8-flash-next-q2_0","messages":[{"role":"user","content":"复现测试：请用 300 字说明机器检查异常 Bank 0 IFU 错误的机理。"}],"max_tokens":300}' \
    -o "/tmp/repro-$c.json" 2>/dev/null

  python3 - "$c" <<'PY'
import json, sys
c = sys.argv[1]
try:
    d = json.load(open(f'/tmp/repro-{c}.json'))
    u = d.get('usage', {})
    print(f"  cycle {c}: 推理成功  输入 {u.get('prompt_tokens')} tok  输出 {u.get('completion_tokens')} tok")
except Exception as exc:
    print(f"  cycle {c}: 无响应（{exc}）")
PY
  sleep 5
done
