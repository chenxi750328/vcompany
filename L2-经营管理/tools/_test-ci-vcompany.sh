#!/usr/bin/env bash
# ci-vcompany.sh 三阶自证
# 一阶：任一项检查失败，脚本必须红
# 二阶：两项都过，脚本必须绿；并且真脚本对当前策略跑一次也必须绿
# 三阶：把末行判据拿掉之后，「必须红」断言不得仍然通过
set -uo pipefail
export CI_SKIP_SELFTEST=1
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/tools/ci-vcompany.sh"
PASS=0; FAIL=0
ok() { PASS=$((PASS+1)); echo "  ok: $1"; }
bad() { FAIL=$((FAIL+1)); echo "  BAD: $1"; }

fixture() {
  local zrc="$1" prc="$2" dest="$3"
  local T
  T="$(mktemp -d)"
  mkdir -p "$T/tools"
  cp "$SRC" "$T/tools/ci-vcompany.sh"
  sed -i '/_test-ci-vcompany.sh/d' "$T/tools/ci-vcompany.sh"
  printf 'import sys\nsys.exit(%s)\n' "$zrc" > "$T/tools/zones-check.py"
  printf 'import sys\nsys.exit(%s)\n' "$prc" > "$T/tools/prod-version-check.py"
  if [[ -n "$dest" ]]; then
    cp "$T/tools/ci-vcompany.sh" "$dest"
  fi
  echo "$T"
}

expect_red() {
  local script="$1" label="$2"
  local out rc
  set +e
  out="$(bash "$script" 2>&1)"
  rc=$?
  set -e
  if [[ "$rc" -ne 0 && "$out" == *FAIL* ]]; then ok "$label"; else bad "$label rc=$rc"; fi
}

T1="$(fixture 1 0 "")"
expect_red "$T1/tools/ci-vcompany.sh" "zones 失败必须红"
rm -rf "$T1"

T1b="$(fixture 0 1 "")"
expect_red "$T1b/tools/ci-vcompany.sh" "prod 失败必须红"
rm -rf "$T1b"

T2="$(fixture 0 0 "")"
set +e
out2="$(bash "$T2/tools/ci-vcompany.sh" 2>&1)"
rc2=$?
set -e
if [[ "$rc2" -eq 0 && "$out2" == *PASS* && "$out2" == *"ci_root=$T2"* ]]; then
  ok "两项通过的夹具必须绿，且 ci_root 是脚本所在树"
else
  bad "夹具绿路径未绿 rc=$rc2"
fi
rm -rf "$T2"

set +e
out_live="$(bash "$SRC" 2>&1)"
rc_live=$?
set -e
if [[ "$rc_live" -eq 0 && "$out_live" == *"pass=2 fail=0"* ]]; then
  ok "当前策略上真脚本绿"
else
  bad "真脚本未绿 rc=$rc_live"
  printf '%s\n' "$out_live" | tail -8
fi

T3="$(fixture 1 0 "")"
sed -i 's/^\[ "\$fail" = 0 \]$/true/' "$T3/tools/ci-vcompany.sh"
set +e
out3="$(bash "$T3/tools/ci-vcompany.sh" 2>&1)"
rc3=$?
set -e
if [[ "$rc3" -eq 0 && "$out3" == *FAIL* ]]; then
  ok "末行判据拿掉后，失败的检查不再挡住退出码"
else
  bad "拿掉判据后退出码仍非 0（测不到空壳） rc=$rc3"
fi
rm -rf "$T3"

if grep -q 'bash tools/_test-ci-vcompany.sh' "$SRC"; then
  ok "真脚本接上三阶自证"
else
  bad "真脚本没有接上三阶自证"
fi
tmp="$(mktemp)"
grep -v 'bash tools/_test-ci-vcompany.sh' "$SRC" > "$tmp"
if grep -q 'bash tools/_test-ci-vcompany.sh' "$tmp"; then
  bad "拿掉调用后仍被认为接上了"
else
  ok "拿掉调用后不再算接上"
fi
rm -f "$tmp"

echo "--- pass=$PASS fail=$FAIL"
[[ "$FAIL" -eq 0 ]]
