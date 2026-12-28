#!/usr/bin/env bash
# 用量灯检测三阶自证，并证明 check-rules 不再把 R6 算进失败数。
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/tools/check-usage-light.py"
RULES="$ROOT/tools/check-rules.sh"
PASS=0; FAIL=0
ok(){ PASS=$((PASS+1)); echo "  ok: $1"; }
bad(){ FAIL=$((FAIL+1)); echo "  BAD: $1"; }
T="$(mktemp -d)"
printf '%s
' '{"agents":[{"name":"甲","level":"red"}]}' > "$T/red.json"
printf '%s
' '{"agents":[{"name":"乙","level":"green"}]}' > "$T/ok.json"
set +e
out1="$(python3 "$SRC" "$T/red.json" 2>&1)"; rc1=$?
set -e
if [[ "$rc1" -ne 0 && "$out1" == *红灯* ]]; then ok "红灯必须退出 1"; else bad "红灯未红 rc=$rc1"; fi
set +e
rc2="$(python3 "$SRC" "$T/ok.json" >/dev/null 2>&1; echo $?)"; 
set -e
if [[ "$rc2" -eq 0 ]]; then ok "没有红灯必须退出 0"; else bad "绿灯未绿 rc=$rc2"; fi
cp "$SRC" "$T/stripped.py"
sed -i '/sys.exit(1)/d' "$T/stripped.py"
set +e
rc3="$(python3 "$T/stripped.py" "$T/red.json" >/dev/null 2>&1; echo $?)"; 
set -e
if [[ "$rc3" -eq 0 ]]; then ok "删掉退出 1 之后，红灯文件不再挡住退出码"; else bad "删掉退出 1 后仍非 0 rc=$rc3"; fi
if grep -q 'C R6 ".*_test-check-usage-light.sh' "$RULES" && ! grep -q 'W R6 ' "$RULES" && ! grep -q 'C R6 .*check-usage-light.py' "$RULES"; then
  ok "CI 跑检测脚本的用例：超限必须报红"
else
  bad "CI 仍在用现场用量数字当失败条件"
fi
rm -rf "$T"
echo "--- pass=$PASS fail=$FAIL"
[[ "$FAIL" -eq 0 ]]
