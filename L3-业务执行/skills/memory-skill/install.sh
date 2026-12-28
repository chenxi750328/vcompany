#!/bin/bash
# 把记忆技能安装到指定平台的 skills 目录（符号链接，改一处全生效）
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
TARGETS=(
  "$HOME/.dsh-02/skills"
  "$HOME/.claude/skills"
  "$HOME/.openclaw/skills"
)
for t in "$@"; do TARGETS+=("$t"); done
for dir in "${TARGETS[@]}"; do
  [ -d "$dir" ] || continue
  ln -sfn "$SRC" "$dir/memory-skill"
  echo "已安装 → $dir/memory-skill"
done
echo "完成。用法见 $SRC/SKILL.md"
