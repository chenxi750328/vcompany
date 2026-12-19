#!/usr/bin/env bash
# 复算判据脚本：验证 45200 warm 轮是否丢「本轮新增的真实 user 消息」
# 用法: ./tools/gw-warm-test.sh [端口]
# 只读探测，不改生产代码。
set -uo pipefail
PORT=${1:-45200}
BASE="http://127.0.0.1:${PORT}/v1/chat/completions"

uniq() { python3 -c "import time,random;print(int(time.time()*1000),random.randint(1000,9999))"; }

run() { # $1=json body
  curl -s -m 150 "$BASE" -H 'Content-Type: application/json' -d "$1" \
    | python3 -c "import sys,json
try:
    d=json.load(sys.stdin)
    c=(d.get('choices') or [{}])[0].get('message',{}).get('content','')
    u=d.get('usage') or {}
    print('  reply:', (c or '')[:120].replace(chr(10),' '))
    print('  tokens:', u.get('prompt_tokens'), '/', u.get('completion_tokens'))
except Exception as e:
    print('  parse-fail:', e)"
}

ID=$(uniq)
Q1="复算A-${ID}: 45200 的 effort 映射是否生效？只回一行。"
Q2="复算B-${ID}: 1234567 乘以 7 等于多少？只回数字。"

echo "=== 用例 1：cold 轮（只有真问题） ==="
run "{\"model\":\"cursor-grok-4.6\",\"messages\":[{\"role\":\"system\",\"content\":\"复算助手，只回一行\"},{\"role\":\"user\",\"content\":\"$Q1\"}]}"

echo "=== 用例 2：warm 轮（真问题 + 时间戳，真问题是本轮新增） ==="
run "{\"model\":\"cursor-grok-4.6\",\"messages\":[{\"role\":\"system\",\"content\":\"复算助手，只回一行\"},{\"role\":\"user\",\"content\":\"$Q1\"},{\"role\":\"assistant\",\"content\":\"已生效。\"},{\"role\":\"user\",\"content\":\"$Q2\"},{\"role\":\"user\",\"content\":\"Time sampled while preparing turn 999, step 1: 2026-10-14T10:00:00+08:00\"}]}"

echo "=== 用例 3：warm 轮（只有时间戳，无真问题） ==="
run "{\"model\":\"cursor-grok-4.6\",\"messages\":[{\"role\":\"system\",\"content\":\"复算助手，只回一行\"},{\"role\":\"user\",\"content\":\"$Q1\"},{\"role\":\"assistant\",\"content\":\"已生效。\"},{\"role\":\"user\",\"content\":\"Time sampled while preparing turn 1000, step 1: 2026-10-14T10:10:00+08:00\"}]}"

echo "=== 用例 4：key 稳定性（同一真问题，不同时间戳，两次请求） ==="
for ts in 10:20:00 10:30:00; do
  run "{\"model\":\"cursor-grok-4.6\",\"messages\":[{\"role\":\"system\",\"content\":\"复算助手，只回一行\"},{\"role\":\"user\",\"content\":\"$Q1\"},{\"role\":\"assistant\",\"content\":\"已生效。\"},{\"role\":\"user\",\"content\":\"Time sampled while preparing turn 1001, step 1: 2026-10-14T${ts}\"}]}"
done
