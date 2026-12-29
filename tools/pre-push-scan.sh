#!/bin/bash
# TSK-EXE-20261229162719-850 范围③：推送前私有路径扫描
# 用法：在仓根目录执行 bash tools/pre-push-scan.sh
# 判据：rc=0 干净；rc=1 发现私有路径（输出逐条列出）。
# 扫描两层：① 全部本地 ref 的已提交树 ② 工作区文件系统（含被 .gitignore 忽略的文件——负控 TC1 要求拦住 touch data/private-probe.json）
# 白名单：data/.gitkeep、data/README.md、data/examples/**（范例数据）
set -uo pipefail
cd "$(git rev-parse --show-toplevel 2>/dev/null)" || { echo "not a git repo"; exit 2; }

ALLOW_RE='^data/(\.gitkeep|README\.md|examples/)'
PRIVATE_RE='^data/'
declare -a VIOL=()

# 层1：已提交树（所有本地分支+远端跟踪 ref）
while IFS= read -r f; do
  [[ "$f" =~ $PRIVATE_RE ]] && ! [[ "$f" =~ $ALLOW_RE ]] && VIOL+=("commit:$f")
done < <(git -c core.quotePath=false for-each-ref --format='%(refname)' | while read -r r; do git -c core.quotePath=false ls-tree -r --name-only "$r" 2>/dev/null; done | sort -u | grep '^data/' || true)

# 层2：工作区文件系统（含 ignored——负控必须拦住）
if [ -d data ]; then
  while IFS= read -r f; do
    rel="${f#./}"
    [[ "$rel" =~ $PRIVATE_RE ]] && ! [[ "$rel" =~ $ALLOW_RE ]] && VIOL+=("worktree:$f")
  done < <(find data -type f 2>/dev/null)
fi

# 去重报告
if [ "${#VIOL[@]}" -gt 0 ]; then
  echo "PRE-PUSH SCAN: FAIL — 发现 ${#VIOL[@]} 个私有路径（data/ 非白名单）:"
  printf '%s\n' "${VIOL[@]}" | sort -u
  echo "处置：移出 data/ 或加入白名单（范例数据放 data/examples/）后再推。"
  exit 1
fi
echo "PRE-PUSH SCAN: OK — data/ 无私有路径（白名单: .gitkeep/README.md/examples/）"
exit 0
