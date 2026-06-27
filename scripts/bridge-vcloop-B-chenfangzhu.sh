#!/usr/bin/env bash
# 陈方柱 LOOP tick 入口（默认 30m）
exec "$(dirname "$0")/bridge-vcloop-loop.sh" "${1:-1800}" chenfangzhu
