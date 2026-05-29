#!/bin/bash
# vcompany → GitHub 分层 Token（ag 默认 / vp 委托 / president 合入）
# 用法:
#   bash scripts/push-github.sh              # AG Token，推当前分支
#   VCOMPANY_PUSH_ROLE=vp bash scripts/push-github.sh
#   VCOMPANY_PUSH_ROLE=president VCOMPANY_ALLOW_MAIN_PUSH=1 bash scripts/push-github.sh
set -euo pipefail
VC="$(cd "$(dirname "$0")/.." && pwd)"
cd "$VC"

ROLE="${VCOMPANY_PUSH_ROLE:-ag}"
ENV_CANDIDATES=(
  "${ENV_FILE:-}"
  "$VC/.env"
  "$VC/.env.vp.local"
  "/home/cx/agentfuture/.env"
  "${HOME}/.env"
)
for _e in "${ENV_CANDIDATES[@]}"; do
  [[ -n "$_e" && -f "$_e" ]] || continue
  set -a
  # shellcheck source=/dev/null
  source "$_e" 2>/dev/null || true
  set +a
done

case "$ROLE" in
  president)
    USER="${CHENXI750328AI_GITHUB_USER:-chenxi750328ai}"
    PAT="${CHENXI750328AI_GITHUB_PAT:-}"
    LABEL="总裁主号"
    ;;
  vp|vp-delegated)
    USER="${VCOMPANY_VP_GITHUB_USER:-${CHENXI750328AI_GITHUB_USER:-chenxi750328ai}}"
    PAT="${VCOMPANY_VP_GITHUB_PAT:-}"
    LABEL="VP 委托"
    if [[ -z "$PAT" ]]; then
      echo "FAIL: VP 委托需 VCOMPANY_VP_GITHUB_PAT（见 docs/04-ops/GitHub权限与Token分工_V1.md）" >&2
      exit 1
    fi
    ;;
  ag|*)
    USER="${VCOMPANY_AG_GITHUB_USER:-${CHENXI750328AI_GITHUB_USER:-chenxi750328ai}}"
    PAT="${VCOMPANY_AG_GITHUB_PAT:-${CHENXI750328AI_GITHUB_PAT:-}}"
    LABEL="AG"
    if [[ -z "$PAT" ]]; then
      echo "FAIL: 需 VCOMPANY_AG_GITHUB_PAT 或 CHENXI750328AI_GITHUB_PAT" >&2
      exit 1
    fi
    if [[ -z "${VCOMPANY_AG_GITHUB_PAT:-}" && -n "${CHENXI750328AI_GITHUB_PAT:-}" ]]; then
      echo "WARN: 仍用主号 PAT 推送 — 请尽快换 VCOMPANY_AG_GITHUB_PAT（machine user）" >&2
    fi
    ;;
esac

BR="$(git rev-parse --abbrev-ref HEAD)"
if [[ "$BR" == "main" && "${VCOMPANY_ALLOW_MAIN_PUSH:-}" != "1" ]]; then
  echo "FAIL: 禁止推 main（开 PR 或 VCOMPANY_ALLOW_MAIN_PUSH=1 + president 角色）" >&2
  exit 1
fi

ORIGIN="$(git remote get-url origin 2>/dev/null || true)"
REPO="$(echo "$ORIGIN" | sed -n 's|.*github\.com/\([^/]*/[^/]*\)\.git|\1|p')"
REPO="${REPO:-chenxi750328ai/vcompany}"
URL="https://${USER}:${PAT}@github.com/${REPO}.git"
export VCOMPANY_PUSH_ROLE="$ROLE"

for i in 1 2 3; do
  echo "🔄 [$LABEL] push $BR → $REPO (attempt $i/3)…"
  if git push "$URL" "$BR"; then
    echo "✅ 已推送 $BR"
    exit 0
  fi
  [[ "$i" -lt 3 ]] && sleep 15
done
echo "FAIL: 推送失败（网络/TLS 或 Token 权限）" >&2
exit 1
