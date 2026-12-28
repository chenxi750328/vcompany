#!/usr/bin/env bash
# _test-ci-template.sh — ci-template.sh 三阶自证
# 一阶：失败的项目测试必须红
# 二阶：空检查在干净检出必须绿
# 三阶：坏语法放在 PROJECT_ROOT（另一份检出）不得把本提交判红
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TPL="$ROOT/tools/templates/ci-template.sh"
PASS=0; FAIL=0
ok() { PASS=$((PASS+1)); echo "  ok: $1"; }
bad() { FAIL=$((FAIL+1)); echo "  BAD: $1"; }

T="/tmp/ci-tpl-test-$$"
rm -rf "$T"
mkdir -p "$T/good/tools" "$T/badlive/tools"
printf 'def (\n' > "$T/badlive/tools/bad.py"

fill() {
  local dest="$1" testcmd="$2"
  sed -e 's|^PROJECT_NAME=.*|PROJECT_NAME="fixture"|' \
      -e "s|^PROJECT_ROOT=.*|PROJECT_ROOT=\"$T/badlive\"|" \
      -e "s|^CI_TEST_CMD=.*|CI_TEST_CMD=\"$testcmd\"|" \
      "$TPL" > "$dest"
  chmod +x "$dest"
}

fill "$T/good/tools/ci.sh" "false"
set +e
out1="$(bash "$T/good/tools/ci.sh" 2>&1)"
rc1=$?
set -e
if [[ "$rc1" -ne 0 && "$out1" == *"FAIL"* ]]; then ok "坏测试必须红 rc=$rc1"; else bad "坏测试未红 rc=$rc1"; fi

fill "$T/good/tools/ci.sh" ""
set +e
out2="$(bash "$T/good/tools/ci.sh" 2>&1)"
rc2=$?
set -e
if [[ "$rc2" -eq 0 && "$out2" == *"PASS"* && "$out2" == *"ci_root=$T/good"* ]]; then
  ok "干净检出必须绿且 ci_root 是脚本所在树"
else
  bad "干净检出未绿 rc=$rc2"
fi

if [[ "$out2" != *"bad.py"* && "$out2" != *"❌ Python"* ]]; then
  ok "PROJECT_ROOT 里的坏语法没有被扫到"
else
  bad "扫到了 PROJECT_ROOT 而不是本提交"
fi

rm -rf "$T"
echo "--- pass=$PASS fail=$FAIL"
[[ "$FAIL" -eq 0 ]]
