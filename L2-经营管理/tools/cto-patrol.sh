#!/usr/bin/env bash
# CTO 30 分钟巡检（一次调用干完，不再一回合绕 7~10 次）
# 2026-11-20 总裁令：钱 = 往返次数 × 上下文。把巡检压成一个脚本，是本席降本的第一条硬动作。
set -uo pipefail
cd /home/cx/dptest || exit 1
OUT=/tmp/cto-patrol.out
{
  echo "== 回合预算（本会话）=="
  python3 tools/turn-budget.py now --log --max 3
  echo "== 回合预算（今日按席位）=="
  python3 tools/turn-budget.py report --log | tail -14
  echo "== 会话体检 =="
  python3 tools/dfx-session-doctor.py 2>&1 | grep -E "^  (❌|⏳|🍽|🧟|🗄|🔁|🗜|💉)|合计：" | head -20
  echo "== 总裁工作台 =="
  code=$(curl -s -m 15 -o /tmp/pt.json -w '%{http_code}' http://127.0.0.1:8300/api/president-todo)
  n=$(python3 -c "import json;print(len(json.load(open('/tmp/pt.json',encoding='utf-8')).get('president_items') or []))" 2>/dev/null || echo ERR)
  echo "HTTP $code ｜ 待办 $n 条"
  echo "== AP 超时 =="
  grep -c "Request timed out" /tmp/cto-patrol.out 2>/dev/null || echo 0
  echo "== 待 VP 补全队列（没有入口的队列=卡静默消失）=="
  echo "  口径（VP 2026-11-21）：报警看增量，看板看总量"
  python3 tools/format-fix-queue.py --strict 2>&1 | head -12
  echo "== 只进不出（显式带 --strict）=="
  python3 tools/dispatch-backlog.py --strict 2>&1 | grep -E "STRICT|今日新建" | tail -2
} > "$OUT" 2>&1

# 退出码逐个记进回执：VP 2026-11-21 判据——巡检是 --strict 的唯一显式调用方，
# 连续 3 天没带就该撤掉这条判据；没有回执就无从查证。
python3 tools/dispatch-backlog.py --strict >/tmp/pt-strict.out 2>&1; STRICT_RC=$?
python3 tools/format-fix-queue.py --strict >/tmp/pt-fixq.out 2>&1; FIXQ_RC=$?
UN=$(grep -oP '★ unresolved\s+\K\d+' /tmp/pt-fixq.out || true)
NEW=$(grep -oP '）：\K\d+(?=  ← 报警)' /tmp/pt-fixq.out || grep -oP '：\K\d+(?=  ← 报警)' /tmp/pt-fixq.out || true)
python3 - "$STRICT_RC" "$FIXQ_RC" "${UN:-}" "${NEW:-}" <<'PY' >> "$OUT" 2>&1
import datetime, json, sys
strict, fixq, un, new = sys.argv[1:5]
rec = {"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
       "strict_rc": int(strict), "format_fix_rc": int(fixq),
       "format_fix_unresolved": int(un) if un.isdigit() else None,
       "format_fix_new": int(new) if new.isdigit() else None,
       "by": "tools/cto-patrol.sh"}
open("/home/cx/dptest/reports/evidence/cto-patrol.jsonl", "a", encoding="utf-8").write(
    json.dumps(rec, ensure_ascii=False) + "\n")
print("回执:", json.dumps(rec, ensure_ascii=False))
PY
python3 tools/mem-write.py --clone DP --scope seat --append \
  --text "## $(date '+%m-%d %H:%M')｜CTO巡检（单脚本）$(grep -E '当前回合往返' $OUT | head -1) $(grep -E '分布：' $OUT | head -1) $(grep -E '^HTTP' $OUT | head -1)" >/dev/null
cat "$OUT"
echo "== 台面终态回归（已裁的不许再要求重裁）==
python3 tools/test-board-retired.py 2>&1 | tail -3
RETIRED_RC=${PIPESTATUS[0]}

== owner 校验回归守卫（rc: 0=全绿 2=不可信 1=FAIL）=="
python3 tools/owner-validation-hook.py > /tmp/ov.out 2>&1; ov_rc=$?
tail -1 /tmp/ov.out
case $ov_rc in
  0) echo "  owner 校验：PASS" ;;
  2) echo "  ⚠️ owner 校验：UNTRUSTED（有 SKIP 用例 ⇒ 判据未被验证，不得当通过，已写 trigger）" ;;
  *) echo "  ❌ owner 校验：FAIL（已写 trigger，小脑会叫醒）" ;;
esac
