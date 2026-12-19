#!/bin/bash
# 统一通知：飞书(自建直连 REST，不经 openclaw) + Windows 气泡（两个通道都可单独关）
# 用法: notify.sh "标题" "正文" [--no-feishu] [--no-toast]
set -u
TITLE="${1:?用法: notify.sh <标题> <正文> [--no-feishu] [--no-toast]}"; BODY="${2:-}"
shift 2 2>/dev/null || shift $#
NO_FEISHU=0; NO_TOAST=0
for a in "$@"; do case "$a" in --no-feishu) NO_FEISHU=1;; --no-toast) NO_TOAST=1;; esac; done
LOG=/home/cx/dptest/reports/notify.log; mkdir -p "$(dirname "$LOG")"
MSG="$TITLE
$BODY"
R=""
# ── 飞书（自建通道：直连 open.feishu.cn REST；不经过 openclaw）──
if [ "$NO_FEISHU" = 0 ]; then
  if timeout 60 python3 /home/cx/dptest/tools/feishu-bridge/send.py "$MSG" >/dev/null 2>&1; then R="$R feishu=ok"; else R="$R feishu=FAIL"; fi
fi
# ── Windows 气泡（ASCII 脚本 + 中文走参数，已在早前验证）──
if [ "$NO_TOAST" = 0 ]; then
  PS=/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe
  if timeout 60 "$PS" -NoLogo -NoProfile -NonInteractive -File "C:\\Users\\chenx\\Downloads\\wsl-toast.ps1" "$TITLE" "$BODY" >/dev/null 2>&1; then R="$R toast=ok"; else R="$R toast=FAIL"; fi
fi
printf '[%s] %s | %s%s\n' "$(date '+%F %T')" "$TITLE" "${BODY:0:120}" "$R" >> "$LOG"
echo "notify:$R  ($LOG)"
