#!/bin/bash
# strata-ab2.sh —— 双相位 A/B（变体 + 基线都【窗口内冷启】，消除"冷 vs 热"不对称）
#
# 判据链（治理版）：
#   判据1 QWFN1004 的门禁 必须 rc=0(OPEN)，再经判据2 兜底确认 rc=0(OPEN) —— 一致才动手；
#   判据1 rc=3(GATE_ERROR) ⇒ 绝不放行，只重试；两判据不一致 ⇒ 放弃。
# 产物：/mnt/h/runbook/strata-ab/{fixed-variant-kv-q4.json, fixed-baseline-int8.json, ab2-*.log}
#      判据台账 gate-ledger.jsonl
#
# 用法: strata-ab2.sh [变体名] [--key value...]
set -u
ROOT=/home/cx/dptest
OUT=/mnt/h/runbook/strata-ab
VAR=${1:-kv-q4}; shift || true
EXTRA=("$@")
[ ${#EXTRA[@]} -eq 0 ] && EXTRA=(--kv q4_0)
WANT=$(for i in "${!EXTRA[@]}"; do [ "${EXTRA[$i]}" = "--kv" ] && echo "${EXTRA[$((i+1))]}"; done | head -1)
WANT=${WANT:-q4_0}
GATE_WINDOW=${GATE_WINDOW:-300}
DEADLINE=${DEADLINE:-$(date -d '+12 minutes' +%H:%M)}
LEDGER=$OUT/gate-ledger.jsonl
LOG=$OUT/ab2-$(date +%m%d-%H%M).log
mkdir -p "$OUT"; exec > >(tee -a "$LOG") 2>&1
say() { echo "[$(date '+%F %T')] $*"; }
ledger() { python3 -c "
import json,sys,time
open('$LEDGER','a',encoding='utf-8').write(json.dumps({'ts':time.strftime('%Y-%m-%d %H:%M:%S'),'variant':'$VAR','round':int('$1'),'kind':'$2','rc':'$3','detail':'''$4'''.strip()[:400]},ensure_ascii=False)+'\n')" 2>/dev/null || true; }

say "=== 双相位 A/B 启动：变体=$VAR 期望kv=$WANT 截止=$DEADLINE 门禁窗口=${GATE_WINDOW}s ==="
ROUND=0; OPEN=0; ERRS=0
while :; do
  ROUND=$((ROUND+1)); NOW=$(date +%H:%M)
  [ "$NOW" \> "$DEADLINE" ] && { say "❌ 超截止仍未获一致 OPEN → 放弃"; break; }
  python3 $ROOT/tools/strata-quiescence-gate.py --window "$GATE_WINDOW" > /tmp/g1.txt 2>&1; R1=$?
  if [ $R1 -eq 0 ]; then
    ledger "$ROUND" his-gate 0 "$(tr '\n' ' ' < /tmp/g1.txt)"
    say "判据1 门禁 OPEN → 判据2 兜底确认…"
    python3 $ROOT/tools/strata-fallback-gate.py "$GATE_WINDOW" > /tmp/g2.txt 2>&1; R2=$?
    ledger "$ROUND" fallback-confirm "$R2" "$(tr '\n' ' ' < /tmp/g2.txt)"
    sed 's/^/    /' /tmp/g2.txt
    if [ $R2 -eq 0 ]; then OPEN=1; say "✅ 两判据一致 OPEN → 动手"; break; fi
    say "❌ 两判据不一致 → 按治理放弃"; break
  elif [ $R1 -eq 1 ]; then
    ledger "$ROUND" his-gate 1 "$(tr '\n' ' ' < /tmp/g1.txt)"
    say "判据1 CLOSED：$(grep -m1 -i blocker /tmp/g1.txt | tr -d '\n')"; sleep 30
  else
    ERRS=$((ERRS+1)); ledger "$ROUND" his-gate-error 3 "$(tail -4 /tmp/g1.txt | tr '\n' ' ')"
    say "判据1 GATE_ERROR（第 $ERRS 次）⇒ 状态未知，绝不放行，重试"; sleep 30
  fi
done
[ $OPEN -eq 1 ] || { say "退出（未动手，生产零接触）"; exit 1; }

say "--- 相位1：变体 $VAR（冷启）---"
bash $ROOT/tools/strata-phase.sh "variant-$VAR" "$WANT" "${EXTRA[@]}" 2>&1 | tail -20; RC1=${PIPESTATUS[0]}
say "--- 相位2：基线 int8（同样冷启）---"
bash $ROOT/tools/strata-phase.sh "baseline-int8" "int8" 2>&1 | tail -20; RC2=${PIPESTATUS[0]}

say "--- 恢复生产 ---"
sudo -n systemctl start strata 2>/dev/null || systemctl start strata 2>/dev/null || true
R=0; for i in $(seq 1 40); do curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 && { R=1; break; }; sleep 3; done
say "生产恢复=$R（$(systemctl is-active strata)）"

say "=== 对照：基线(int8) vs 变体($VAR) ==="
python3 $ROOT/tools/strata-compare.py "$OUT/fixed-baseline-int8.json" "$OUT/fixed-variant-$VAR.json" 2>&1
say "=== 页锁归因（RSS 拆解）==="
python3 - <<'PYEOF'
import json
for tag in ("baseline-int8", "variant-kv-q4"):
    try:
        d = json.load(open(f"/mnt/h/runbook/strata-ab/fixed-{tag}.json"))
        em = d.get("engine_mem") or {}
        print("  %-15s VmRSS=%-8s RssShmem(页锁)=%-8s RssAnon=%-7s VmSwap=%-7s 页锁占比=%s%%" % (
            tag, em.get("VmRSS"), em.get("RssShmem"), em.get("RssAnon"), em.get("VmSwap"), em.get("pinned_share_pct")))
    except Exception as e:
        print(f"  {tag}: 缺数据 {e}")
PYEOF
say "=== 完成（rc: variant=$RC1 baseline=$RC2 errs=$ERRS）日志=$LOG ==="
