#!/bin/bash
# 安装到 git common dir 的 hooks/（所有 worktree 共享同一份）。
set -euo pipefail
# 安装脚本本身可用 $0 定位源文件（在 scripts/ 下，不在 .git/hooks/）
SRC_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOOKS_SRC="$SRC_ROOT/scripts/git-hooks"
cd "$SRC_ROOT"
COMMON="$(git rev-parse --git-common-dir)"
# common-dir 可能是相对路径
case "$COMMON" in
  /*) GIT_HOOKS="$COMMON/hooks" ;;
  *) GIT_HOOKS="$(cd "$SRC_ROOT" && cd "$COMMON/hooks" && pwd)" ;;
esac
mkdir -p "$GIT_HOOKS"
for h in commit-msg pre-push; do
  install -m 755 "$HOOKS_SRC/$h" "$GIT_HOOKS/$h"
  echo "OK: $GIT_HOOKS/$h"
done
echo "vcompany git hooks 已安装（Author/任务号/main 门禁；worktree 用 show-toplevel）"
