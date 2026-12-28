#!/bin/bash
# memory-repo-commit.sh — 把记忆层文件提交到独立仓（/home/cx/dptest/.memory-git）
#
# 2026-11-27 总裁令：「迁独立仓」。主仓 .gitignore 已把记忆文件排除（11-20 裁决），
# 后果是磁盘事故无法回滚；独立仓与主仓的分支操作完全隔离，自己留历史。
#
# 用法：bash tools/memory-repo-commit.sh ["提交说明"]
# 退出码：0 已提交/无变化；2 仓库缺失
set -u
R=/home/cx/dptest
G=$R/.memory-git
[ -d "$G" ] || { echo "memory-repo-commit: 仓库不存在 $G" >&2; exit 2; }
export GIT_DIR=$G GIT_WORK_TREE=$R
msg=${1:-"memory: auto $(date '+%Y-%m-%dT%H:%M:%S')"}

# 明确路径（不放 -A，避免把工作树其它东西吸进来）
git add -f reports/claims.jsonl reports/claims-manual.jsonl memory/MEMORY.md 2>/dev/null
for f in $(ls -1 $R/data/*/memory/*.md $R/reports/memory-views/*.md 2>/dev/null); do
  sz=$(stat -c %s "$f" 2>/dev/null || echo 0)
  if [ "$sz" -le 524288 ]; then
    git add -f "${f#$R/}" 2>/dev/null
  else
    # 超大记忆文件（如 4MB+ 的 recent.md）逐次入仓会每次 +2MB，改为每日一次快照，
    # 放在 reports/backup/memory/（本身入仓，每天一份，可回滚到天）。
    _snap="$R/reports/backup/memory/$(basename "$(dirname "$f")")-$(basename "$f" .md)-$(date +%Y%m%d).md"
    [ -f "$_snap" ] || { mkdir -p "$(dirname "$_snap")"; cp -p "$f" "$_snap"; }
  fi
done

if git diff --cached --quiet 2>/dev/null; then
  exit 0
fi
git -c user.name='陈小九' -c user.email='chenxiaojiu@vcompany.local' \
    commit -q -m "$msg" && echo "memory-repo-commit: $(git log --oneline -1)"
