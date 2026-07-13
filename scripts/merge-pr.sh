#!/bin/bash
# 总裁 / 受委托 VP 合并 PR（需对应 PAT + GitHub Ruleset 配合）
set -euo pipefail
VC="$(cd "$(dirname "$0")/.." && pwd)"
cd "$VC"
PR="${1:-}"
ROLE="${VCOMPANY_PUSH_ROLE:-president}"
REPO="${VCOMPANY_GITHUB_REPO:-chenxi750328ai/vcompany}"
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

PR_JSON="$(gh pr view "$PR" --repo "$REPO" --json state,reviewDecision,statusCheckRollup,url 2>/dev/null || true)"
if [[ -z "$PR_JSON" ]]; then
  echo "FAIL: 无法读取 PR #$PR（$REPO）" >&2
  exit 1
fi

read -r STATE REVIEW_DECISION QA_FAIL <<<"$(PR_JSON="$PR_JSON" python3 <<'PY'
import json, os
data = json.loads(os.environ["PR_JSON"])
state = data.get("state") or ""
review = data.get("reviewDecision") or ""
rollup = data.get("statusCheckRollup") or []
qa = [c for c in rollup if (c.get("name") or "").lower() == "qa"]
qa_fail = "ok"
if not qa:
    qa_fail = "missing"
else:
    for c in qa:
        con = (c.get("conclusion") or "").lower()
        st = (c.get("status") or "").lower()
        if con == "success":
            continue
        if st in ("queued", "in_progress", "pending") or not con:
            qa_fail = "pending"
            break
        qa_fail = "fail"
        break
print(state, review, qa_fail)
PY
)"

if [[ "$STATE" != "OPEN" ]]; then
  echo "FAIL: PR #$PR state=$STATE（非 OPEN，拒绝 merge）" >&2
  exit 1
fi
if [[ "$REVIEW_DECISION" != "APPROVED" ]]; then
  echo "FAIL: PR #$PR reviewDecision=${REVIEW_DECISION:-<empty>}（需 APPROVED）" >&2
  echo "      请在 GitHub 网页 Approve 后再运行本脚本。" >&2
  exit 1
fi
case "$QA_FAIL" in
  missing)
    echo "FAIL: PR #$PR 无 qa status check 记录" >&2
    exit 1
    ;;
  pending)
    echo "FAIL: PR #$PR qa 尚未 success（仍在跑或 queued）" >&2
    exit 1
    ;;
  fail)
    echo "FAIL: PR #$PR qa 未通过" >&2
    exit 1
    ;;
esac

gh pr merge "$PR" --merge --repo "$REPO"
echo "✅ PR #$PR merged (role=$ROLE)"
