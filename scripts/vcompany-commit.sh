#!/bin/bash
# 带公司 Author + 任务号 的 commit 包装（hook 会二次校验）
set -euo pipefail
VC="$(cd "$(dirname "$0")/.." && pwd)"
cd "$VC"

AS=""
MSG=""
TASK=""
REPO="$VC"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --as) AS="$2"; shift 2 ;;
    --task) TASK="$2"; shift 2 ;;
    --repo) REPO="$2"; shift 2 ;;
    -m) MSG="$2"; shift 2 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

declare -A NAME EMAIL
NAME[president]="陈菩提"
EMAIL[president]="chenxi750328@users.noreply.github.com"
NAME[vp]="陈小五-VP"
EMAIL[vp]="vp@vcompany.local"
NAME[pm]="陈小二-PM-PO"
EMAIL[pm]="pm@vcompany.local"
NAME[syseng]="陈方思-SYSENG"
EMAIL[syseng]="syseng@vcompany.local"
NAME[dev]="陈正飞-DEV"
EMAIL[dev]="dev@vcompany.local"
NAME[qa]="陈正孤-QA"
EMAIL[qa]="qa@vcompany.local"
NAME[ops]="陈正秋-OPS"
EMAIL[ops]="ops@vcompany.local"
NAME[chenxiaojiu]="陈小九"
EMAIL[chenxiaojiu]="chenxiaojiu@vcompany.local"

if [[ -z "$AS" || -z "$MSG" ]]; then
  echo "用法: $0 --as president|vp|pm|syseng|dev|qa|ops|chenxiaojiu [--repo <path>] -m '[TASK-001] type: 摘要'" >&2
  exit 2
fi
if [[ -z "${NAME[$AS]:-}" ]]; then
  echo "FAIL: --as 必须是 president|vp|pm|syseng|dev|qa|ops|chenxiaojiu" >&2
  exit 2
fi
if [[ "$MSG" != \[*\]* ]]; then
  if [[ -n "$TASK" ]]; then
    MSG="[$TASK] $MSG"
  else
    echo "FAIL: -m 首行须以 [任务号] 开头，或加 --task" >&2
    exit 2
  fi
fi
if [[ ! -d "$REPO/.git" ]]; then
  echo "FAIL: --repo 不是 git 仓库根: $REPO" >&2
  exit 2
fi
cd "$REPO"

export VCOMPANY_COMMIT_AS="$AS"
git commit --author="${NAME[$AS]} <${EMAIL[$AS]}>" -m "$MSG"
echo "✅ committed as ${NAME[$AS]}"
