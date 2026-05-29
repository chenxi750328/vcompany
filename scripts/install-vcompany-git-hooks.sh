#!/bin/bash
set -euo pipefail
VC="$(cd "$(dirname "$0")/.." && pwd)"
HOOKS_SRC="$VC/scripts/git-hooks"
GIT_HOOKS="$VC/.git/hooks"
mkdir -p "$GIT_HOOKS"
for h in commit-msg pre-push; do
  install -m 755 "$HOOKS_SRC/$h" "$GIT_HOOKS/$h"
  echo "OK: $GIT_HOOKS/$h"
done
echo "vcompany git hooks 已安装（Author/任务号/main 门禁）"
