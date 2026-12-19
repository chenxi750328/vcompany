#!/usr/bin/env bash
# cursor-usage-sync.sh —— 自动导出 Cursor 官方用量 CSV 并同步进仓
#
# 全程零 token：只做 UI 自动化和文件搬运，不调模型。
# 由 cron 调用；失败只记日志，不影响其它任务。
#
# 流程：
#   1. 调 Windows PowerShell 抓取脚本（从已登录的 Chrome 点 Export CSV）
#   2. 把收件箱里的 CSV 复制进 reports/cursor-usage/
#   3. 保留最近 30 份，更老的删掉
set -u
REPO=/home/cx/dptest
INBOX=/mnt/c/home/cx/dptest/cursor-usage-inbox
DEST="$REPO/reports/cursor-usage"
LOG="$REPO/reports/cursor-usage-sync.log"

mkdir -p "$DEST" "$INBOX"
say() { echo "$(date '+%F %T')  $*" >> "$LOG"; }

say "=== sync start ==="
PS1="$REPO/tools/cursor-usage-fetch.ps1"
if [ ! -f "$PS1" ]; then
  say "抓取脚本不存在: $PS1"
  exit 1
fi
WINPATH=$(wslpath -w "$PS1" 2>/dev/null)
if [ -z "$WINPATH" ]; then
  say "wslpath 失败，跳过"
  exit 1
fi

out=$(powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$WINPATH" -MaxAgeHours 6 2>&1)
rc=$?
echo "$out" | tail -8 >> "$LOG"
say "抓取退出码: $rc"
if [ $rc -ne 0 ]; then
  say "抓取失败（Chrome 可能没开或页面被关），本轮跳过。历史 CSV 仍然有效。"
fi

# 同步（不管抓取成功与否都同步一次，可能上次留了文件）
n=0
for f in "$INBOX"/*.csv; do
  [ -f "$f" ] || continue
  base=$(basename "$f")
  if [ ! -f "$DEST/$base" ]; then
    cp "$f" "$DEST/$base" && n=$((n + 1))
  fi
done
say "同步 $n 个新 CSV，目录现有 $(ls -1 "$DEST"/*.csv 2>/dev/null | wc -l) 份"

# 只保留最近 30 份
ls -1t "$DEST"/*.csv 2>/dev/null | tail -n +31 | while read -r old; do
  rm -f "$old" && say "清理旧 CSV: $(basename "$old")"
done

# 清理 Windows 收件箱里已同步的（保留最近 2 份兜底）
ls -1t "$INBOX"/*.csv 2>/dev/null | tail -n +3 | while read -r old; do
  rm -f "$old"
done

say "=== sync done ==="
exit 0
