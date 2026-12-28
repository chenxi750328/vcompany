#!/bin/bash
# claim-change.sh —— 改完文件后【一条命令认领】：走安全闸门重启 + 登记已知良好
# 为什么存在：我今天三次"改文件不走闸门"⇒ 守卫/CI 反复报红 ✗ 还吵到总裁 ✗
# 用法： tools/claim-change.sh <service> <file> [file2 ...]
set -uo pipefail
svc="${1:?用法: claim-change.sh <service> <file...>}"; shift
files=$(IFS=,; echo "$*")
exec /home/cx/dptest/tools/safe-restart.sh --service "$svc" --files "$files"
