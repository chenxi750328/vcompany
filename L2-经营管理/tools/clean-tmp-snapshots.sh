#!/usr/bin/env bash
# 清理 /tmp/dsh-workspace-changes-*（按最后修改时间，保留最近 N 分钟内的）
# 用法: clean-tmp-snapshots.sh [KEEP_MIN=60] [DRY=yes|no]
# 兼具 root / 普通用户（内部按需 sudo）
set -uo pipefail
KEEP_MIN=${1:-60}
DRY=${2:-yes}

if [ "$(id -u)" -eq 0 ]; then SUDO=""; else SUDO="sudo"; fi

echo "保留策略：最近 ${KEEP_MIN} 分钟内修改过的保留，其余删除（dry=${DRY}）"

total_kb=0
n=0
for d in /tmp/dsh-workspace-changes-*; do
  [ -d "$d" ] || continue
  case "$d" in
    /tmp/dsh-workspace-changes-*) ;;
    *) echo "  跳过异常路径: $d"; continue ;;
  esac
  age_min=$(( ( $(date +%s) - $(stat -c %Y "$d") ) / 60 ))
  sz=$(du -sk "$d" 2>/dev/null | cut -f1)
  sz_h=$(du -sh "$d" 2>/dev/null | cut -f1)
  if [ "$age_min" -gt "$KEEP_MIN" ]; then
    if [ "$DRY" = "no" ]; then
      $SUDO rm -rf --one-file-system "$d" && echo "  ✅ 已删 $(basename "$d")  ${sz_h}  闲置 ${age_min} 分钟"
    else
      echo "  [dry] 将删 $(basename "$d")  ${sz_h}  闲置 ${age_min} 分钟"
    fi
    total_kb=$(( total_kb + sz ))
    n=$(( n + 1 ))
  fi
done

echo "共 $n 个目录，合计 $(( total_kb / 1024 )) MB"
[ "$DRY" = "no" ] && { du -sh /tmp 2>/dev/null | sed 's/^/  \/tmp 现在: /'; df -h / | tail -1 | sed 's/^/  /'; }
