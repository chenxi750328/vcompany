#!/bin/bash
# vcompany → GitHub 分层 Token
#   默认 AG：仅读 vcompany/.env（VCOMPANY_AG_*）
#   总裁/委托：读 .env.delegated.local（CHENXI750328AI_*）
set -euo pipefail
VC="$(cd "$(dirname "$0")/.." && pwd)"
cd "$VC"

ROLE="${VCOMPANY_PUSH_ROLE:-ag}"

_load_env() {
  local f="$1"
  [[ -n "$f" && -f "$f" ]] || return 0
  set -a
  # shellcheck source=/dev/null
  source "$f" 2>/dev/null || true
  set +a
}

case "$ROLE" in
  president)
    _load_env "${ENV_FILE:-}"
    _load_env "$VC/.env.delegated.local"
    USER="${CHENXI750328AI_GITHUB_USER:-chenxi750328ai}"
    PAT="${CHENXI750328AI_GITHUB_PAT:-}"
    LABEL="总裁委托主号"
    if [[ -z "$PAT" ]]; then
      echo "FAIL: president 需 .env.delegated.local 内 CHENXI750328AI_GITHUB_PAT" >&2
      exit 1
    fi
    ;;
  vp|vp-delegated)
    _load_env "${ENV_FILE:-}"
    _load_env "$VC/.env.vp.local"
    _load_env "$VC/.env.delegated.local"
    USER="${VCOMPANY_VP_GITHUB_USER:-${CHENXI750328AI_GITHUB_USER:-chenxi750328ai}}"
    PAT="${VCOMPANY_VP_GITHUB_PAT:-${CHENXI750328AI_GITHUB_PAT:-}}"
    LABEL="VP 委托"
    if [[ -z "$PAT" ]]; then
      echo "FAIL: VP 需 .env.vp.local 或 .env.delegated.local 内 PAT" >&2
      exit 1
    fi
    ;;
  ag|*)
    _load_env "${ENV_FILE:-}"
    _load_env "$VC/.env"
    USER="${VCOMPANY_AG_GITHUB_USER:-chenxi750328ai}"
    PAT="${VCOMPANY_AG_GITHUB_PAT:-}"
    LABEL="AG bot"
    if [[ -z "$PAT" ]]; then
      echo "FAIL: 需 vcompany/.env 内 VCOMPANY_AG_GITHUB_PAT" >&2
      exit 1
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
