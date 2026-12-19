#!/bin/bash
# rescue-url.sh —— 打印救援实例当前的可用地址（token 每次重启会变 ⇒ 以日志最后一条为准 ✓）
LOG=/home/cx/.dsh-rescue/rescue.log
URL=$(grep -a "http://127.0.0.1:3089" "$LOG" | tail -1 | grep -oE "http://[^ ]+")
if systemctl --user is-active dsh-rescue >/dev/null; then
  echo "救援实例：$URL"
  echo "（状态：active ｜ 端口 3089 ｜ 若打不开先看：systemctl --user status dsh-rescue）"
else
  echo "救援实例未运行 ✗ ⇒ systemctl --user start dsh-rescue  （然后用本命令取新地址）"
fi
