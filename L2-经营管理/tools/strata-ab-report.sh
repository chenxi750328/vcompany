#!/bin/bash
# 观察期到点自动出 A/B 判读并推飞书（2026-10-15 07:45 由 strata-ab-verdict.timer 触发）
# 目的：判读不依赖任何 AG 会话是否活着 —— 观察期结束必须有一次可复算的判定。
set -uo pipefail
cd /home/cx/dptest || exit 1
OUT=$(timeout 300 python3 tools/strata-ab-verdict.py 2>&1)
JSON=$(timeout 300 python3 tools/strata-ab-verdict.py --json 2>/dev/null)
MSG=$(python3 - "$JSON" <<'PY'
import json,sys
try:
    d=json.loads(sys.argv[1])
except Exception:
    print("A/B 判读失败：无法生成 JSON（详见 reports/strata-ab-verdict.json）")
    raise SystemExit(0)
b,o,i=d["baseline"],d["observed"],d["injections"]
print("总裁，24 小时观察期到点，A/B 判读如下（同口径：每 100 轮的撞输出上限轮数）")
print(f"  基线：{b['turns']} 轮 / 撞上限 {b['maxtok_turns']} 次 ⇒ {b['rate_per_100_turns']} 次每百轮")
print(f"  观测：{o['turns']} 轮 / 撞上限 {o['maxtok_turns']} 次 ⇒ {o['rate_per_100_turns']} 次每百轮")
print(f"  期间：看门狗见到故障 {i['watchdog_faults_seen']} 次、纠偏注入 {i['watchdog_corrections']} 次；temperature 注入 {i['temperature_injections']} 次")
print(f"  判定：{d['verdict']}")
print(f"  明细：reports/strata-ab-verdict.json（观测 {d['observation_hours']}h）")
if d["verdict"].startswith("变差"):
    print("按纪律：改动无效 ⇒ 我退报新根因，不自行宣布成功。")
PY
)
printf '%s\n' "$OUT" >> /home/cx/dptest/reports/strata-ab-verdict.log
printf '%s\n' "$MSG" > /tmp/ab-verdict-msg.txt
python3 /home/cx/dptest/tools/feishu-bridge/reply-im.py --text-file /tmp/ab-verdict-msg.txt \
  || python3 /home/cx/dptest/tools/feishu-bridge/group-send.py --text-file /tmp/ab-verdict-msg.txt
