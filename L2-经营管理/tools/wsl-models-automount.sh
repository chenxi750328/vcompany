#!/usr/bin/env bash
# WSL 重启后自动挂回 /mnt/wsl-models（H:\wsl-disks\models-ext4.vhdx）。
# Windows 计划任务只在 Windows 开机/登录时触发，WSL 单独重启时盘会脱开，
# 导致 llama-kv-lanes（8093）建 kv-slots 目录失败、反复重启。
# 流程：已挂载→退出；盘未接上→触发 Windows 任务接盘；再用 wsl.exe -u root 挂载（本机 sudo 禁用）。
set -u
MNT=/mnt/wsl-models
LABEL_DEV=/dev/disk/by-label/wsl-models
TASK="WSL Models Disk Auto Mount"
DISTRO=Ubuntu-22.04
WIN=/mnt/c/Windows/System32
log() { echo "[wsl-models-automount] $*"; }

if findmnt -n "$MNT" >/dev/null 2>&1; then
  log "already mounted: $(findmnt -n -o SOURCE "$MNT")"
  exit 0
fi

if [ ! -e "$LABEL_DEV" ]; then
  log "disk not attached; triggering Windows task: $TASK"
  "$WIN/schtasks.exe" /run /tn "$TASK" >/dev/null 2>&1 || log "schtasks /run returned $?"
  for _ in $(seq 1 60); do
    [ -e "$LABEL_DEV" ] && break
    findmnt -n "$MNT" >/dev/null 2>&1 && { log "mounted by Windows task"; exit 0; }
    sleep 2
  done
fi

if [ ! -e "$LABEL_DEV" ]; then
  log "ERROR: disk still not attached after 120s"
  exit 1
fi

if ! findmnt -n "$MNT" >/dev/null 2>&1; then
  log "disk attached; mounting via wsl.exe -u root"
  (cd /tmp && "$WIN/wsl.exe" -d "$DISTRO" -u root -- mount "$MNT") || log "mount returned $?"
fi

if findmnt -n "$MNT" >/dev/null 2>&1; then
  log "OK: $(findmnt -n -o SOURCE,FSTYPE "$MNT")"
  exit 0
fi
log "ERROR: $MNT still not mounted"
exit 1
