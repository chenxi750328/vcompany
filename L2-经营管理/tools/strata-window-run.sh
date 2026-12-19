#!/bin/bash
# strata-window-run.sh —— 在约定窗口内自动跑一个 Strata 变体（门禁开才动手），并双向汇报
#
# 用法: strata-window-run.sh [变体名] [变体参数...]
#   例: strata-window-run.sh kv-q4 --kv q4_0
# 环境:
#   TARGET_TIME=01:10   开始尝试的时间（HH:MM）
#   DEADLINE=01:22      最晚开始时间（超过就放弃，避免吃掉整个窗口）
#   GATE_WINDOW=300     门禁要求的静默秒数
#
# 安全：任何失败路径都以"恢复生产实例 + 校验健康"收尾；最后再兜底 systemctl start strata。
set -u
OWNER="陈小九-DP"
VAR="${1:-kv-q4}"; shift || true
EXTRA=("$@")
TARGET_TIME="${TARGET_TIME:-01:10}"
DEADLINE="${DEADLINE:-01:22}"
GATE_WINDOW="${GATE_WINDOW:-300}"
ROOT=/home/cx/dptest
OUT=/mnt/h/runbook/strata-ab
LOG=$OUT/window-run-$VAR-$(date +%m%d-%H%M).log
MAILBOX=/home/cx/.dsh-02/storages/session-mail
# TSK-DEL-0478 AC2：默认值改为席位解析（写死 sid 会随会话换代腐化）；env 仍可覆盖
SELF_SESSION="${SELF_SESSION:-$(python3 "$ROOT/tools/sid-resolve.py" --ag chenxiaojiu 2>/dev/null)}"
PEER_SESSION="${PEER_SESSION:-$(python3 "$ROOT/tools/sid-resolve.py" --ag chenzhengfei 2>/dev/null)}"
if [ -z "$SELF_SESSION" ] || [ -z "$PEER_SESSION" ]; then
  echo "[strata-window-run] E_SEAT_UNRESOLVED：席位解析失败，拒绝用历史字面量继续" >&2
  exit 3
fi

mkdir -p "$OUT"
exec > >(tee -a "$LOG") 2>&1

say() { echo "[$(date '+%F %T')] $*"; }
notify() { bash $ROOT/tools/notify.sh "$1" "$2" >/dev/null 2>&1 || true; }
mail() { # $1=session id  $2=text
  python3 - "$MAILBOX/$1.jsonl" "$2" <<'PY' 2>/dev/null || true
import json, sys, uuid, datetime
path, text = sys.argv[1], sys.argv[2]
rec = {"id": str(uuid.uuid4()), "from": "strata-window-run", "to": path.split("/")[-1].replace(".jsonl", ""),
       "text": text, "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(), "tag": "ab-run"}
open(path, "a", encoding="utf-8").write(json.dumps(rec, ensure_ascii=False) + "\n")
PY
}

# ── 判据台账（治理要求：每次门禁判定与兜底启用都必须落格、可复算）──
LEDGER=/mnt/h/runbook/strata-ab/gate-ledger.jsonl
ledger() { # $1=轮次 $2=kind $3=rc $4=说明
  python3 -c "
import json,sys,time
rec={'ts':time.strftime('%Y-%m-%d %H:%M:%S'),'variant':'$VAR','round':int('$1'),'kind':'$2','rc':'$3','detail':'''$4'''.strip()[:400]}
open('$LEDGER','a',encoding='utf-8').write(json.dumps(rec,ensure_ascii=False)+'\n')
" 2>/dev/null || true
}

# ── 门禁：0=OPEN 1=CLOSED 3=脚本崩溃/未知（绝不当成 CLOSED）──
gate_check() {
  local GOUT; GOUT=$(python3 $ROOT/tools/strata-quiescence-gate.py --window "$GATE_WINDOW" 2>&1); RC=$?
  if echo "$GOUT" | grep -qE "Traceback|GATE_ERROR"; then echo "$GOUT" > /tmp/gate-crash.txt; return 3; fi
  case $RC in
    0|1) echo "$GOUT" > /tmp/gate-now.txt; return $RC ;;
    *)   echo "$GOUT" > /tmp/gate-crash.txt; return 3 ;;
  esac
}

# 兜底判据（自建，不依赖他的脚本）：live.state 空闲 + 最近请求静默≥window + 有 strata 进程
fallback_check() {
  python3 - "$GATE_WINDOW" <<'PY'
import json, sys, time, subprocess, urllib.request
window = int(sys.argv[1])
try:
    m = json.load(urllib.request.urlopen("http://127.0.0.1:8080/metrics", timeout=6))
except Exception as e:
    print(f"FALLBACK ERROR: metrics unreachable: {e}"); sys.exit(3)
pids = subprocess.run(["pgrep","-f","engine/strata --serve"], capture_output=True, text=True).stdout.split()
live = (m.get("live") or {})
state = live.get("state")
times = [r.get("time") for r in (m.get("requests") or [])[:8] if r.get("time")]
idle = (time.time() - max(times)) if times else 99999
ok = (not state or state in ("idle","")) and idle >= window and bool(pids)
print(f"FALLBACK {'OPEN' if ok else 'CLOSED'}  state={state!r} lastReqIdle={idle:.0f}s (need>={window}) pids={pids[:1]}")
sys.exit(0 if ok else 1)
PY
}

say "=== 窗口执行器启动：变体=$VAR 参数=${EXTRA[*]-无} 目标=$TARGET_TIME 截止=$DEADLINE 门禁窗口=${GATE_WINDOW}s ==="

# ── 1. 等到目标时间 ──
while [ "$(date +%H:%M)" \< "$TARGET_TIME" ]; do sleep 15; done
say "到达目标时间，开始门禁轮询"

# ── 2. 门禁轮询 ──
OPEN=0; GATE_ERRORS=0; ROUND=0; MISMATCH=0
while :; do
  ROUND=$((ROUND+1))
  NOW=$(date +%H:%M)
  if [ "$NOW" \> "$DEADLINE" ]; then say "❌ 超过截止 $DEADLINE 仍未获得【双判据一致 OPEN】，放弃本次"; break; fi
  gate_check; RC=$?
  case $RC in
    0)  # 判据 1：他的门禁 = OPEN → 必须由判据 2 复核，一致才放行
      ledger "$ROUND" "his-gate" 0 "$(tr '\n' ' ' < /tmp/gate-now.txt)"
      echo "  [判据1·他的门禁] GATE OPEN"
      fallback_check > /tmp/fb.txt 2>&1; FB=$?
      ledger "$ROUND" "fallback-confirm" "$FB" "$(tr '\n' ' ' < /tmp/fb.txt)"
      sed 's/^/    /' /tmp/fb.txt
      if [ "$FB" -eq 0 ]; then OPEN=1; echo "  ✅ 两条判据【一致 OPEN】→ 采用"; break; fi
      MISMATCH=1
      say "❌ 判据不一致（他的门禁=OPEN / 兜底=非OPEN）→ 按治理【放弃】，不放行"
      break
      ;;
    1)  # CLOSED：重试
      say "门禁关：$(grep -m1 -i blocker /tmp/gate-now.txt | tr -d '\n')"
      ledger "$ROUND" "his-gate" 1 "$(tr '\n' ' ' < /tmp/gate-now.txt)"
      sleep 30
      ;;
    *)  # GATE_ERROR（rc=3 或崩溃）：状态未知 —— 绝不放行，只重试与落格
      GATE_ERRORS=$((GATE_ERRORS+1))
      say "GATE_ERROR（第 $GATE_ERRORS 次）：状态未知 —— 既不当 OPEN 也不当 CLOSED，本次不放行，仅重试"
      ledger "$ROUND" "his-gate-error" 3 "$(cat /tmp/gate-now.txt /tmp/gate-crash.txt 2>/dev/null | tail -5 | tr '\n' ' ')"
      sleep 30
      ;;
  esac
done

if [ $OPEN -eq 0 ]; then
  MSG="Strata A/B 未执行：窗口内未获得【双判据一致 OPEN】（变体 $VAR）。生产实例未受任何影响。
· 轮数=$ROUND  GATE_ERROR 次数=$GATE_ERRORS  判据不一致=$MISMATCH
· 判据1 末次输出：$(grep -iE 'GATE|active=|blocker' /tmp/gate-now.txt 2>/dev/null | tr '\n' ' ')
· 判据台账：$LEDGER（每轮 kind/rc/detail 已落格，可复算）"
  notify "Strata A/B 未执行（未获一致 OPEN）" "$MSG"; mail "$SELF_SESSION" "$MSG"; [ -n "$PEER_SESSION" ] && mail "$PEER_SESSION" "$MSG"
  say "退出（未动手）"; exit 0
fi

say "✅ 门禁开，开始执行变体 $VAR"
notify "Strata A/B 开始（$VAR）" "门禁已开，正在停生产实例→起变体→采集。窗口内请勿使用 8080。"
[ -n "$PEER_SESSION" ] && mail "$PEER_SESSION" "陈小九-DP：门禁已开（$(date '+%H:%M')），现在开始跑变体 $VAR。生产实例将短暂离线，跑完立刻恢复并推结果给你。"
START=$(date +%s)

# ── 3. 跑变体（ab.sh 自带 restore：kill 变体 → systemctl start strata → 等就绪）──
( python3 $ROOT/tools/strata-quiescence-gate.py --window "$GATE_WINDOW" --watch 1200 > /tmp/gate-watch.txt 2>&1 ) &
WPID=$!
say "--- 3b. 窗口内基线 smoke（同请求形状，含预热丢弃）---"
curl -s -m 300 -o /dev/null -X POST http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"qwen3.8-flash-next-q2_0","messages":[{"role":"user","content":"预热"}],"max_tokens":64,"temperature":0}' 2>/dev/null
sleep 5
python3 $ROOT/tools/strata-fixed-smoke.py --tag baseline-in-window --out "$OUT/fixed-baseline.json" 2>&1 | tail -5
say "--- 3c. 变体 $VAR ---"
bash $ROOT/tools/strata-kvrun.sh "$VAR" "${EXTRA[@]-}" 2>&1 | tail -45
RC_AB=$?
kill $WPID 2>/dev/null
FLIP=$(grep -c FLIPPED /tmp/gate-watch.txt 2>/dev/null || echo 0)
say "门禁看护：窗口内活动翻转=$FLIP"
CMP=$(python3 $ROOT/tools/strata-compare.py "$OUT/fixed-baseline.json" "$OUT/fixed-$VAR.json" 2>&1)
say "=== 基线 vs 变体 ==="; echo "$CMP"
DUR=$(( $(date +%s) - START ))
say "ab.sh 退出码=$RC_AB，用时 ${DUR}s"

# ── 4. 兜底恢复 + 健康校验 ──
for i in $(seq 1 20); do curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 && break; sleep 3; done
if ! curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1; then
  say "⚠️ 8080 未就绪 → 兜底 systemctl start strata"
  systemctl start strata; sleep 15
fi
HEALTH=$(curl -s -m 6 http://127.0.0.1:8080/api/health 2>/dev/null)
ACTIVE=$(systemctl is-active strata)
SMOKE=$(curl -s -m 60 -X POST http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"qwen3.8-flash-next-q2_0","messages":[{"role":"user","content":"回复两个字：恢复"}],"max_tokens":16}' 2>/dev/null | head -c 200)
METRICS=$(curl -s -m 6 http://127.0.0.1:8080/metrics 2>/dev/null | python3 -c "
import sys,json
try:
    d=json.load(sys.stdin); e=d.get('engine',{}); h=d.get('hardware',{})
    print('kv=%s expert_slots=%s RSS=%.0fMiB GPU=%.0f/%.0fMiB free=%.0fMiB' % (e.get('kv'), e.get('expert_slots'), h.get('ram_used',0)/1048576, h.get('gpu_mem_used',0)/1048576, h.get('gpu_mem_total',0)/1048576, e.get('vram_free_mib',0)))
except Exception as ex: print('metrics 解析失败', ex)")

SUMMARY="变体 $VAR 跑完（用时 ${DUR}s，kvrun rc=$RC_AB，门禁翻转=$FLIP）
$CMP
· 生产恢复: systemctl=${ACTIVE} health=$(echo "$HEALTH" | head -c 80)
· 关键指标: $METRICS
· smoke: $(echo "$SMOKE" | head -c 120)
· 变体产物: $OUT/$VAR.metrics.txt / $VAR.smoke.txt / $VAR.engine.log
· 本次日志: $LOG"
say "=== 汇总 ==="; echo "$SUMMARY"
notify "Strata A/B 完成（$VAR）" "$SUMMARY"
mail "$SELF_SESSION" "$SUMMARY"
[ -n "$PEER_SESSION" ] && mail "$PEER_SESSION" "陈小九-DP：变体 $VAR 已跑完并已恢复生产。
$SUMMARY
聚合 tok/s 与 overlap 复算我随后按你的口径（逐请求 start/end 时间戳，overlap=Σ每请求延迟/墙钟）补给你。"
say "=== 结束 ==="
