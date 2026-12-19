#!/bin/bash
# Qwen4-35B 独占窗口守夜（真源；由 q4-35b-window-run.sh 复制/安装到窗口目录）
# 作用：WINDOW 标记存在期间，每 2 s 清掉任何 llama-server（ollama / 27B 自动重载会抢卡）
# 判据：只看 WINDOW 文件；窗口结束（runner 删 WINDOW）后 2 s 内自然退出
WINDOW="${Q4_WINDOW_DIR:-/tmp/q4bench}/WINDOW"
while [ -f "$WINDOW" ]; do
  for p in $(pgrep -f '[l]lama-server' 2>/dev/null); do
    kill -9 "$p" 2>/dev/null && echo "$(date +%H:%M:%S) killed $p"
  done
  sleep 2
done
