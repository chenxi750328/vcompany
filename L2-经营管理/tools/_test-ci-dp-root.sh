#!/usr/bin/env bash
# 三阶：候选检出解析
# 一阶：候选里都没有机检脚本，必须红
# 二阶：只有第二个候选有脚本，桩被调用且整段绿
# 三阶：第一个候选不存在、第二个候选的检查失败时必须红
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TPL="$ROOT/tools/templates/ci-template.sh"
PASS=0; FAIL=0
ok() { PASS=$((PASS+1)); echo "  ok: $1"; }
bad() { FAIL=$((FAIL+1)); echo "  BAD: $1"; }

T="$(mktemp -d)"
mkdir -p "$T/proj/tools" "$T/second/tools" "$T/second/data" "$T/first/tools" "$T/first/data"
sed -e 's|^PROJECT_NAME=.*|PROJECT_NAME="fixture"|' \
    -e 's|^PROJECT_ROOT=.*|PROJECT_ROOT="/tmp"|' \
    -e 's|^ZONES_PROJECT=.*|ZONES_PROJECT="fixture"|' \
    -e 's|^CI_TEST_CMD=.*|CI_TEST_CMD=""|' \
    "$TPL" > "$T/proj/tools/ci.sh"
chmod +x "$T/proj/tools/ci.sh"
printf '{}\n' > "$T/second/data/git-policy.json"
printf '{}\n' > "$T/first/data/git-policy.json"
stamp() {
  printf 'import pathlib,sys\npathlib.Path(__file__).with_name("ran").write_text("1")\nsys.exit(%s)\n' "$1" > "$2"
}
stamp 0 "$T/second/tools/zones-check.py"
stamp 0 "$T/second/tools/prod-version-check.py"
stamp 1 "$T/first/tools/zones-check.py"
stamp 0 "$T/first/tools/prod-version-check.py"

set +e
out1="$(DP_ROOT_CANDIDATES="$T/missing-a $T/missing-b" bash "$T/proj/tools/ci.sh" 2>&1)"
rc1=$?
set -e
if [[ "$rc1" -ne 0 && "$out1" == *"不在 dptest"* ]]; then ok "候选都没有脚本必须红"; else bad "空候选未红 rc=$rc1"; fi

rm -f "$T/second/tools/ran" "$T/first/tools/ran"
set +e
out2="$(DP_ROOT_CANDIDATES="$T/missing-a $T/second" bash "$T/proj/tools/ci.sh" 2>&1)"
rc2=$?
set -e
if [[ "$rc2" -eq 0 && "$out2" == *PASS* && -f "$T/second/tools/ran" && ! -f "$T/first/tools/ran" ]]; then
  ok "只用第二个候选，并且检查通过时绿"
else
  bad "第二候选未绿 rc=$rc2"
fi

rm -f "$T/first/tools/ran"
set +e
out3="$(DP_ROOT_CANDIDATES="$T/missing-a $T/first" bash "$T/proj/tools/ci.sh" 2>&1)"
rc3=$?
set -e
if [[ "$rc3" -ne 0 && "$out3" == *FAIL* && -f "$T/first/tools/ran" ]]; then
  ok "回退后检查失败必须红"
else
  bad "回退后的失败被放过 rc=$rc3"
fi

rm -rf "$T"
echo "--- pass=$PASS fail=$FAIL"
[[ "$FAIL" -eq 0 ]]
