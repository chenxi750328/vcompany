#!/usr/bin/env bash
# engine.py 是验收尺子 —— 改它必须双向回归（AP 2026-11-18 纪律）
# 用法: tools/deskcheck/dual-run.sh <8300-dump.txt> <DSH-dump.txt>
set -uo pipefail
E="$(dirname "$0")/engine.py"
A="${1:?需要 8300 dump 路径}"
B="${2:?需要 DSH dump 路径}"
for pair in "8300:$A" "DSH:$B"; do
  name="${pair%%:*}"; file="${pair#*:}"
  [ -f "$file" ] || { echo "$name: 缺 dump ($file)"; continue; }
  python3 "$E" "$file" | python3 -c "
import sys,json
d=json.load(sys.stdin); s=d['summary']
print('%s: cards=%d complete=%d ratio=%s quotes_ok=%s' % ('$name', s['cards'], s['complete'], s['complete_ratio'], s['all_quotes_verified']))
"
done
