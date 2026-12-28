#!/bin/bash
# check-shared-tools.sh —— 共享工具"已改"的机械判据（陈小九-DP 与 QWFN1004 共建）
# 判据1: git status --short 必须为空（**含未跟踪 ??** —— 只查 ' M' 会漏）
# 判据2: 每笔改动有 commit，且 message 带任务标签 [TB-001]/[COG-OPS]/...
# 用法: bash tools/check-shared-tools.sh [目录...]
set -u
if [ $# -gt 0 ]; then DIRS=("$@"); else DIRS=(tools/feishu-bridge tools/dsh-session-mail); fi
cd "$(dirname "$0")/.." || exit 1
rc=0
for d in "${DIRS[@]}"; do
  echo "── $d ──"
  st=$(git status --short "$d")
  if [ -z "$st" ]; then echo "  ✅ 判据1 通过：无未提交/未跟踪改动"; else echo "  ❌ 判据1 失败（未提交内容不算生效）："; echo "$st" | sed 's/^/     /'; rc=1; fi
  echo "  判据2 最近提交："
  git log --oneline -3 -- "$d" | sed 's/^/     /'
  bad=$(git log --oneline -20 -- "$d" | grep -vcE '\[(TB|COG|WO)[-0-9A-Za-z]*\]' || true)
  if [ "${bad:-0}" -gt 0 ]; then echo "     ⚠️ 有 $bad 笔提交缺任务标签"; fi
done
echo
if [ $rc -eq 0 ]; then echo "✅ 全部通过（未提交=未生效 判据满足）"; else echo "❌ 存在未生效改动 —— 先提交再声称'已改'"; fi
exit $rc
