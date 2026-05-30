#!/bin/bash
# 总裁 / 受委托 VP 合并 PR（需对应 PAT + GitHub 分支保护配合）
set -euo pipefail
VC="$(cd "$(dirname "$0")/.." && pwd)"
cd "$VC"
PR="${1:-}"
ROLE="${VCOMPANY_PUSH_ROLE:-president}"
if [[ -z "$PR" ]]; then
  echo "用法: VCOMPANY_PUSH_ROLE=president|vp $0 <pr-number>" >&2
  exit 2
fi
case "$ROLE" in
  president)
  export VCOMPANY_PUSH_ROLE=president
    ;;
  vp|vp-delegated)
    export VCOMPANY_PUSH_ROLE=vp
    ;;
  *)
    echo "FAIL: merge 仅 president 或 vp 委托" >&2
    exit 1
    ;;
esac
gh pr merge "$PR" --merge --repo chenxi750328ai/vcompany
echo "✅ PR #$PR merged (role=$ROLE)"
