#!/usr/bin/env bash
# 陈方思 LOOP tick 入口（默认 30m · 与 §4.8.7 /loop 小脑wake 一致）
exec "$(dirname "$0")/bridge-vcloop-loop.sh" "${1:-1800}" chenfangsi
