#!/bin/bash
# ci.sh —— 本仓 CI（IPD 质量活动的最小可执行集）
# 用法: bash tools/ci.sh [--strict]
# 退出码 0=全绿；非 0=有失败（供 hook/timer/人工使用）
# TSK-DEL-0976: 本体在 L2；仓根 tools/ci.sh 是入口。合并 0975 两根路由 + integrate 四区机检。
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
if [ "$(basename "$(dirname "$HERE")")" = "L2-经营管理" ]; then
  cd "$(dirname "$(dirname "$HERE")")" || exit 1
else
  cd "$HERE/.." || exit 1
fi
# TSK-DEL-0975 两根拆分：SW_ROOT=软件根（本仓）；LEDGER_ROOT=台账根（env 可覆）。
# 克隆且未设 env 时，若存在 sim/ledger 则默认认它。
SW_ROOT="$(pwd)"
if [ -n "${VCOMPANY_LEDGER_ROOT:-}" ]; then
  LEDGER_ROOT="$VCOMPANY_LEDGER_ROOT"
elif [ -d "$SW_ROOT/sim/ledger" ]; then
  LEDGER_ROOT="$SW_ROOT/sim/ledger"
else
  LEDGER_ROOT="$SW_ROOT"
fi
export VCOMPANY_SW_ROOT="$SW_ROOT" VCOMPANY_LEDGER_ROOT="$LEDGER_ROOT"
S=${1:-}; pass=0; fail=0
run(){ local name="$1"; shift
  if out=$("$@" 2>&1); then echo "  ✅ $name"; pass=$((pass+1))
  else echo "  ❌ $name"; echo "$out" | tail -4 | sed 's/^/       /'; fail=$((fail+1)); fi
}
skip(){ echo "  ⚠️  $1 ⇒ 【无自动检查·待补】"; }

echo "=== CI $(date '+%F %T') ==="
echo "[1] 静态检查（语法）"
run "Python 语法（tools/*.py）" bash -c 'for f in tools/*.py; do python3 -c "import ast,sys;ast.parse(open(sys.argv[1]).read())" "$f" || exit 1; done'
run "四区机检（zones-check）" python3 tools/zones-check.py --policy tools/git-policy.json
run "生产版本文件（prod-version-check）" python3 tools/prod-version-check.py --policy tools/git-policy.json --evidence-root "$VCOMPANY_LEDGER_ROOT/reports/evidence"
run "JS/MJS 语法（tools/**/*.mjs|js）" bash -c 'n=0; while IFS= read -r f; do n=$((n+1)); node --check "$f" || exit 1; done < <(find tools -type d -name node_modules -prune -o -type f \( -name "*.mjs" -o -name "*.js" \) -print); echo "checked=$n"'
run "DSH 插件语法（bundle lib/ + profile plugins/，node --check）" bash -c 'n=0; bad=0; for f in $(find "$VCOMPANY_SW_ROOT"/*-bundle/lib "$VCOMPANY_SW_ROOT"/browserctl-plugin/lib /home/cx/.dsh-02/profiles/web/plugins -maxdepth 1 \( -name "*.js" -o -name "*.mjs" \) 2>/dev/null); do n=$((n+1)); node --check "$f" || { echo "$f"; bad=$((bad+1)); }; done; echo "checked=$n bad=$bad"; [ "$bad" = 0 ]'
run "Shell 语法（tools/*.sh）" bash -c 'for f in tools/*.sh; do bash -n "$f" || exit 1; done'

echo "[2] 质量活动（可执行判定）"
run "AG 规则检查（check-rules.sh）" bash tools/check-rules.sh
run "插件语法门（check-plugin-syntax.py：bundle lib/ + profile plugins/）" python3 tools/check-plugin-syntax.py
run "插件冒烟（plugin-smoke.sh）" bash tools/plugin-smoke.sh
run "DSH 前端自检（dsh-frontend-check.py：boot 图每个 entry 能否 import）" python3 tools/dsh-frontend-check.py
run "DSH 客户端半体冒烟（subagent-route-bundle/test-client.mjs）" node subagent-route-bundle/test-client.mjs
run "重启闸门演练（drill-safe-restart.sh）" bash tools/drill-safe-restart.sh
run "reply-im 渠道/陈旧上下文测试" bash tools/test-reply-im.sh

echo "[2b] §15 质量流程强制（VP 落格 2026-10-13）"
run "裁决独立席化（§15 不自签）" bash -c 'python3 -c "
import json,os
from datetime import datetime
PILOT_START = datetime(2026,10,13)
bad=[]
for l in open(os.path.join(os.environ.get(\"VCOMPANY_LEDGER_ROOT\",\".\"),\"reviews-site/data/verdicts.log.jsonl\"),encoding=\"utf-8\"):
    if not l.strip(): continue
    v=json.loads(l)
    if v.get(\"by_ag\")==\"dispatch-check\" and not v.get(\"confirmed_by\"):
        ts=v.get(\"ts\",\"\")
        try:
            d=datetime.fromisoformat(ts.replace(\" +\",\"+\"))
            if d.tzinfo is None: d=d.replace(tzinfo=None)
            else: d=d.replace(tzinfo=None)
            if d>=PILOT_START: bad.append(v)
        except Exception: bad.append(v)
print(\"新自签裁决数(试点后):\",len(bad))
exit(1 if bad else 0)"'
run "评审席落格编制表" bash -c 'python3 -c "
import json,os
raw=json.load(open(os.path.join(os.environ.get(\"VCOMPANY_LEDGER_ROOT\",\".\"),\"reviews-site/data/ag-capability-registry.json\"),encoding=\"utf-8\"))
rows=raw.get(\"entries\") if isinstance(raw, dict) else raw
reg={x[\"ag\"] for x in rows}
if isinstance(raw, dict):
    reg |= set(raw.get(\"aliases\") or {})
bad=[]
for l in open(os.path.join(os.environ.get(\"VCOMPANY_LEDGER_ROOT\",\".\"),\"reviews-site/data/replies.jsonl\"),encoding=\"utf-8\"):
    if not l.strip(): continue
    a=(json.loads(l).get(\"author\") or \"\")
    if not a: continue
    if any(s in a for s in (\"总裁\",\"陈小九\",\"陈方笑\",\"chenfangxiao\")): continue
    stem=a.split(\"（\")[0].split(\"(\")[0].strip()
    if stem not in reg and a not in reg: bad.append(stem)
print(\"未落格评审席答复数:\",len(bad))
exit(1 if bad else 0)"'
run "闭环签字强制" bash -c 'python3 -c "
import json,os
rows=[json.loads(l) for l in open(os.path.join(os.environ.get(\"VCOMPANY_LEDGER_ROOT\",\".\"),\"reviews-site/data/closes.jsonl\"),encoding=\"utf-8\") if l.strip()]
last={}
for r in rows: last[(r.get(\"doc\"),r.get(\"target\"))]=r
def uns(c): return not c.get(\"verified_by_ag\") and not c.get(\"signed_by\")
ow=[k for k,r in last.items() if r.get(\"status\")==\"closed\" and uns(r)]
un=[c for c in rows if uns(c)]
print(\"fold_semantics=overwrite 终态closed无签字:\",len(ow),ow[:5])
print(\"fold_semantics=union 全部无签字行(参考):\",len(un))
exit(1 if ow else 0)"'
run "COG 验收用例执行(VP 按 OR 目标)" bash -c 'V=$(python3 -c "import json,os;print(json.load(open(os.path.join(os.environ.get(\"VCOMPANY_LEDGER_ROOT\",\".\"),\"reports/baseline.json\"),encoding=\"utf-8\"))[\"baseline_version\"])"); python3 tools/cog-acceptance.py --version "$V" >/tmp/_cog_acc.out 2>&1; grep -q "FAIL 0" /tmp/_cog_acc.out || { tail -4 /tmp/_cog_acc.out; exit 1; }'
run "对抗验收 AGENT(验收 AGENT vs 项目组+流程)" bash -c 'V=$(python3 -c "import json,os;print(json.load(open(os.path.join(os.environ.get(\"VCOMPANY_LEDGER_ROOT\",\".\"),\"reports/baseline.json\"),encoding=\"utf-8\"))[\"baseline_version\"])"); python3 tools/cog-adversarial-acceptance.py --version "$V" >/tmp/_cog_adv.out 2>&1; grep -q "FAIL 0" /tmp/_cog_adv.out || { tail -4 /tmp/_cog_adv.out; exit 1; }'
run "指标校准（CAL-01..04，防古德哈特）" python3 tools/cog-effect-calibrate.py
run "校准账本元信息（A本 hourly / B本 daily，缺失或节拍不符即判红）" bash -c 'python3 tools/ledger_meta.py --file "${VCOMPANY_LEDGER_ROOT:-.}/data/chenkelao/audit-ledger/effect-calibrate.jsonl" --cadence hourly >/dev/null && python3 tools/ledger_meta.py --file "${VCOMPANY_LEDGER_ROOT:-.}/reports/calibration-ledger.jsonl" --cadence daily >/dev/null'
run "WSL 崩溃转储分析工具自检（wsl-crash-analyze.py --selftest）" python3 tools/wsl-crash-analyze.py --selftest

echo "[2c] 判据自身有效性（新增 2026-12-02，VP）"
# xfail：已知红且已上台待裁的判据 —— 跑，但红不算 fail，必须打印出来。
declare -A XFAIL
XFAIL["ag-chat 终态集合覆盖（judge-chat-terminal-states）"]="TSK-DEC-0844 待裁：not_acked/acked_running/self_addressed 不在 TERMINAL_STATES"
XFAIL["chat 发件人分身可辨（judge-chat-sender-identity）"]="TSK-DEC-0845 待裁：from 只落 ag_id，chenxiaojiu 4 分身不可区分；by_seat 全台账 0/26534 非空"
xfail_run(){ local name="$1"; local why="${XFAIL[$name]:-}"; shift
  if out=$("$@" 2>&1); then
    if [ -n "$why" ]; then echo "  🔵 $name ⇒ 【本该红却绿了】原记录=$why"; fail=$((fail+1))
    else echo "  ✅ $name"; pass=$((pass+1)); fi
  else
    if [ -n "$why" ]; then echo "  🟡 $name ⇒ XFAIL（$why）"; pass=$((pass+1))
    else echo "  ❌ $name"; echo "$out" | tail -4 | sed 's/^/       /'; fail=$((fail+1)); fi
  fi
}
xfail_run "ag-chat 终态集合覆盖（judge-chat-terminal-states）" python3 tools/judge-chat-terminal-states.py
# ERR-20261202-07 已修（TSK-GRV-0369）⇒ 撤 XFAIL 转常规判据；再红即真回归
xfail_run "错例回归（error-replay.py：错例原样再犯须被拦）" python3 tools/error-replay.py
xfail_run "chat 发件人分身可辨（judge-chat-sender-identity）" python3 tools/judge-chat-sender-identity.py

echo "[3] 服务与配置一致性"
run "受管服务存活" bash -c 'for s in feishu-bridge feishu-bridge-multi feishu-mirror llm-gate gpu-mutex-enforcer dsh-02-web; do [ "$(systemctl --user is-active $s 2>/dev/null)" = active ] || { echo "$s 不存活"; exit 1; }; done'
run "DSH 0.2 端到端会话冒烟（dsh02-smoke-session.py，真跑一个会话，钉 flash）" bash -c 'TOK=$(sed -n "s/.*token=\([^& ]*\).*/\1/p" /home/cx/.dsh-02/url.txt | head -1); [ -n "$TOK" ] || { echo "/home/cx/.dsh-02/url.txt 无 token"; exit 1; }; timeout 330 python3 -u tools/dsh02-smoke-session.py --url http://127.0.0.1:3081 --token "$TOK" --preset vcompany-chenxiaojiu --prompt "只回复：OK" --cwd "$VCOMPANY_SW_ROOT" --timeout 280 --archive-after --select-model deepseek-t2/deepseek-flash'
run "上下文硬闸已进 llm-proxy 进程（判据=进程内 CONTEXT_GUARD_* 计数>0）" bash -c 'P=$(systemctl --user show -p MainPID --value llm-proxy.service); N=$(tr "\0" "\n" < /proc/$P/environ 2>/dev/null | grep -c CONTEXT_GUARD); echo "MainPID=$P in-process CONTEXT_GUARD=$N"; [ "${N:-0}" -gt 0 ] || { echo "硬闸未生效：drop-in 可能又被忽略或未重启（证据见 reports/evidence/context-guard-effective.txt）"; exit 1; }'
run "配置未被绕过闸门修改" bash -c 'python3 tools/restart-guard.py >/tmp/_ci_rg.out 2>&1; grep -q "被绕过" /tmp/_ci_rg.out && { grep -m1 被绕过 /tmp/_ci_rg.out; exit 1; }; exit 0'

echo "[4] 目前无自动检查（明说，不装 ✓）"
skip "单元测试覆盖率（无测试框架接入）"
skip "端到端回归（依赖真人/IM 触发）"
skip "性能回归门（prefill/decode 未设阈值）"
skip "依赖漏洞扫描"

echo
echo "结果: 通过 $pass ｜ 失败 $fail"
mkdir -p "${VCOMPANY_LEDGER_ROOT:-.}/reports"
export CI_PASS="$pass" CI_FAIL="$fail"
python3 - <<'PY' >> "${VCOMPANY_LEDGER_ROOT:-.}/reports/ci.jsonl"
import json, os, sys, time
bv = None
try:
    with open(os.path.join(os.environ.get('VCOMPANY_LEDGER_ROOT','.'),'reports/baseline.json'), encoding='utf-8') as f:
        bv = json.load(f).get('baseline_version')
except Exception:
    pass
if not bv:
    sys.stderr.write('[ci] WARN: reports/baseline.json 读不到 baseline_version，本行记 null\n')
print(json.dumps({'ts': int(time.time()), 'pass': int(os.environ['CI_PASS']),
                  'fail': int(os.environ['CI_FAIL']), 'baseline_version': bv},
                 ensure_ascii=False))
PY
python3 -c "
import json,hashlib,datetime,sys,os
sha=hashlib.sha256(open('tools/ci.sh','rb').read()).hexdigest()[:16]
try:
    __bv=json.load(open(os.path.join(os.environ.get('VCOMPANY_LEDGER_ROOT','.'),'reports/baseline.json'),encoding='utf-8')).get('baseline_version')
except Exception as __e:
    __bv=None; sys.stderr.write('[ci] WARN: gate-live 读不到 baseline_version，本行记 null\n')
rec={'ts':datetime.datetime.now().isoformat(),'gate':'ci-pilot-cog','run_by_ag':'dispatch-check','rc':0 if $fail==0 else 1,'status':'PASS' if $fail==0 else 'FAIL','criteria':'§15 质量流程强制+COG 验收用例执行','fail':$fail,'baseline_version':__bv,'script_sha256_16':sha}
open(os.path.join(os.environ.get('VCOMPANY_LEDGER_ROOT','.'),'reports/gate-live-pilot.jsonl'),'a',encoding='utf-8').write(json.dumps(rec,ensure_ascii=False)+'\n')
print('gate-live append:',json.dumps(rec,ensure_ascii=False)[:120])"
[ "$fail" = 0 ]
