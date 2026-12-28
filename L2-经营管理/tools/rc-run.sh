#!/usr/bin/env bash
# rc-run.sh —— 取**真 rc**，并把输出与 rc 分开存（陈方弦 2026-11-29T04:12 §二 的判据，落成工具）
#
# 为什么需要它：`cmd 2>&1 | tail -6 | cut -c1-170; echo "rc=$?"` 打出来的是 **cut 的**退出码。
#   `tail`/`cut`/`head`/`grep` 在输入存在时**恒为 0** ⇒ 最不会被怀疑的错，就是它一直返回 0 的那个错。
#   同族三成员：`|| true`、`2>/dev/null`、**管道末端的 `$?`** —— 三者共同点：都让"失败"变成 0。
#
# 用法：
#   tools/rc-run.sh OUT_FILE -- python3 tools/x.py --json       # 真 rc 打到 stdout 第二段
#   tools/rc-run.sh OUT_FILE --pipe TAIL -- python3 x.py | tail # 需要管道时，取 PIPESTATUS[0] 并说明
# 输出（stdout 最后一行）：
#   REAL_rc=<n>|of=<cmd>|out=<file>|pipeline=<none|PIPESTATUS[0]|PIPESTATUS[n]>|bytes=<n>
set -u
OUT=${1:?用法: rc-run.sh OUT_FILE -- CMD...}; shift
PIPE=""
if [ "${1:-}" = "--pipe" ]; then PIPE=${2:?}; shift 2; fi
[ "${1:-}" = "--" ] && shift
if [ $# -eq 0 ]; then echo "REAL_rc=64|err=no-command"; exit 64; fi

if [ -z "$PIPE" ] || [ "$PIPE" = "none" ]; then
  # 无管道：$? 就是工具的退出码
  "$@" > "$OUT" 2>&1
  rc=$?
  idx="none"
else
  # 有管道：显式声明取的是 PIPESTATUS 的第几位（默认 0 = 被检命令本身）
  case "$PIPE" in
    TAIL) set -- "$@" ; "$@" 2>&1 | tail -n 40 > "$OUT"; rc=${PIPESTATUS[0]}; idx="PIPESTATUS[0]";;
    *)    "$@" 2>&1 | "$PIPE" > "$OUT"; rc=${PIPESTATUS[0]}; idx="PIPESTATUS[0]";;
  esac
fi
bytes=$(wc -c < "$OUT" 2>/dev/null || echo 0)
printf 'REAL_rc=%s|cmd=%s|out=%s|pipeline=%s|bytes=%s\n' "$rc" "$*" "$OUT" "$idx" "$bytes"
exit "$rc"
