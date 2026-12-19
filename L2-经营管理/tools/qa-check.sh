#!/usr/bin/env bash
# qa-check.sh —— 测试 AG 的一条命令质量门（业界工具 + 自研窄检查器）
# 用法：bash tools/qa-check.sh <文件...>   │  bash tools/qa-check.sh --ft
set -uo pipefail
cd "$(dirname "$0")/.." || exit 2
VENV="$HOME/.local/venvs/qa-tools"
RUFF="$VENV/bin/ruff"; PYTEST="$VENV/bin/pytest"
[ -x "$RUFF" ] || { echo "[qa] ruff 未装：$RUFF"; exit 2; }
if [ "${1:-}" = "--ft" ]; then
  set -- tools/_test-ft-acceptance.py tools/_test-dispatch-unify-20261125.py \
         tools/_test-scheduler-ft.py tools/step2-autosched-check.py
fi
rc=0
echo "── ① ruff（E9 语法/F63 无效占位/F7 语法级/F82 未定义名/E722 裸 except）──"
"$RUFF" check --select E9,F63,F7,F82,E722 --output-format concise "$@" || rc=1
echo "── ② 死断言/吞异常（AST 窄检查）──"
python3 tools/check-dead-tests.py "$@" || rc=1
echo "── ③ 判据脚本是否真跑（有 chk 的脚本必须打印结果行）──"
for f in "$@"; do
  if grep -q "chk(" "$f"; then
    out=$(timeout 900 python3 "$f" 2>&1); code=$?
    line=$(printf '%s\n' "$out" | grep -E "结果：" | tail -1)
    n_run=$(printf '%s\n' "$out" | grep -cE "^  (✅|❌)")
    n_src=$(grep -cE "^chk\(" "$f")
    printf "  %-46s rc=%s 执行断言 %s / 源码 chk %s  %s\n" "$(basename "$f")" "$code" "$n_run" "$n_src" "${line:0:40}"
    [ "$code" = 0 ] || rc=1
    [ "$n_run" -ge "$n_src" ] || { echo "     ⚠️ 执行数 < 源码数 ⇒ 有断言没跑（死代码或提前 return）"; rc=1; }
  fi
done
echo "[qa] $([ $rc = 0 ] && echo PASS || echo FAIL)"
exit $rc
