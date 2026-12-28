#!/bin/bash
# test-reply-im.sh —— reply-im 的渠道选择/陈旧上下文回归测试（质量活动 ✓）
# 判据：① 陈旧上下文 ⇒ 拒绝（rc=3）② 默认 ⇒ 普通群消息 ③ --thread ⇒ 话题回复
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
TMP=$(mktemp -d); pass=0; fail=0
ok(){ echo "  ✅ $1"; pass=$((pass+1)); }; no(){ echo "  ❌ $1  实际: $2"; fail=$((fail+1)); }

mk(){ # mk <file> <ts>
  printf '{"chat_id":"oc_TEST","message_id":"om_TEST","ts":%s}' "$2" > "$TMP/$1"
}
# 用 --session 指向临时上下文文件所在会话名（脚本按 <session>.json 读取）
SESS_STALE="session-stale-test"; SESS_FRESH="session-fresh-test"
REPORTS=reports/im-context; mkdir -p "$REPORTS"
mk "$SESS_STALE.json" "$(python3 -c 'import time;print(int(time.time())-7200)')"
mk "$SESS_FRESH.json" "$(python3 -c 'import time;print(int(time.time()))')"

out=$(python3 tools/feishu-bridge/reply-im.py --session "$SESS_STALE" --dry "陈旧测试" 2>&1); rc=$?
[ "$rc" = "3" ] && ok "陈旧上下文被拒绝（rc=3 ✓）" || no "陈旧上下文应拒绝" "rc=$rc"

out=$(python3 tools/feishu-bridge/reply-im.py --session "$SESS_FRESH" --dry "默认测试" 2>&1); rc=$?
echo "$out" | grep -qE "非线程|普通" && ok "默认=普通群消息（不被折叠 ✓）" || no "默认应为普通群消息" "$(echo "$out"|tail -2|tr '\n' ' ')"

out=$(python3 tools/feishu-bridge/reply-im.py --session "$SESS_FRESH" --thread --dry "话题测试" 2>&1); rc=$?
echo "$out" | grep -q "话题\|线程" && ok "--thread=话题回复 ✓" || no "--thread 应为话题回复" "$(echo "$out"|tail -2|tr '\n' ' ')"

rm -f "$REPORTS/$SESS_STALE.json" "$REPORTS/$SESS_FRESH.json"; rm -rf "$TMP"
echo; echo "  结果: 通过 $pass ｜ 失败 $fail"; [ "$fail" = 0 ]
