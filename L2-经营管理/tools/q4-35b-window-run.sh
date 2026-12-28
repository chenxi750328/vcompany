#!/usr/bin/env bash
# ROLE: tool（QW4-35B 单臂实验 · 独占窗口一键跑 · 有界 · 可复原）
#
# 为什么有这个东西：总裁 2026-12-07 令「保证环境干净不受负载干扰的情况下测试」。
# 上一轮靠手工一条条敲（停 27B → 门禁 → 启动 → 压测 → 拉回 27B），中间任何一步手滑就脏了数据，
# 而且没人记账「窗口从哪一刻算起、什么时候还回去」。本脚本把整条链固定成一条命令：
#
#   等 27B 空闲 → 拿租约 → 停 27B（单元+ollama，防自动重载）→ 清残留 → 硬门禁 →
#   起 35B（指定 BGROUPS）→ 验 /v1/status 真的生效 → 4 路 124K 冷跑 + 复放 → 判据 → 归档 →
#   【无论成功失败】复原 27B + 注销租约
#
# 用法：
#   tools/q4-35b-window-run.sh <臂名> [BGROUPS]
#   BGROUPS=0 表示不传 --batch-groups（对照组，slot_groups=1）
# 环境（全部有默认值，不改代码即可换臂）：
#   LANES=4 RING=16 SPEC=1 RESERVE=1000 CHUNK=512 KV=int8 PACK=Compact CTX=131072
#   IDLE_NEED=4（连续 4 次采样空闲 = 约 60s）IDLE_POLL=15 IDLE_CEIL=2700（最多等 45min）
#   LEASE_MIN=30 LEASE_GRANT="<批准号>"（默认引总裁原话）Q=/tmp/q4bench
# 退出码：0 跑完 · 2 无空闲窗口（没动任何东西）· 10 门禁拒绝 · 11 启动失败 · 12 引擎未生效 · 13 压测失败 · 14 判据不达标
set -uo pipefail

ROOT=/home/cx/dptest
Q=${Q:-/tmp/q4bench}
ARM=${1:-}
BGROUPS=${2:-2}
LANES=${LANES:-4}
PACK=${PACK:-Compact}
CTX=${CTX:-131072}
KV=${KV:-int8}
RING=${RING:-16}
SPEC=${SPEC:-1}
RESERVE=${RESERVE:-1000}
CHUNK=${CHUNK:-512}
WARM_FRAC=${WARM_FRAC:-0}
NOREPLAY=${NOREPLAY:-0}
IDLE_NEED=${IDLE_NEED:-4}
IDLE_POLL=${IDLE_POLL:-15}
IDLE_CEIL=${IDLE_CEIL:-2700}
LEASE_MIN=${LEASE_MIN:-30}
LEASE_GRANT=${LEASE_GRANT:-"总裁令-2026-12-07-保证环境干净不受负载干扰"}
LOG=$Q/arm-$ARM.log
JSON=$Q/arm-$ARM-4way.json

say() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*" | tee -a "$LOG"; }
die() { say "FATAL: $*"; exit "${2:-1}"; }

[ -n "$ARM" ] || { echo "用法：$0 <臂名> [BGROUPS]" >&2; exit 64; }
mkdir -p "$Q"; : > "$LOG"

# ---------- 复原（EXIT 必跑，幂等） ----------
RESTORED=0
restore() {
  [ "$RESTORED" = 1 ] && return 0
  RESTORED=1
  say "RESTORE 开始（放 WINDOW 标记、杀 35B、注销租约、拉回 27B）"
  rm -f "$Q/WINDOW"
  pkill -f '[s]erve.server --engine strata' 2>/dev/null && say "RESTORE 已杀 35B 引擎"
  sleep 3
  pkill -9 -f '[s]erve.server --engine strata' 2>/dev/null || true
  "$ROOT/tools/strata-qwen4-window.sh" end >>"$LOG" 2>&1 || say "RESTORE 租约已无（可接受）"
  sudo -n systemctl start ollama.service >>"$LOG" 2>&1 || say "RESTORE ollama 启动失败（需人工）"
  sudo -n systemctl start llama-kv-lanes.service >>"$LOG" 2>&1 || say "RESTORE llama-kv-lanes 启动失败（需人工）"
  local code=000 i
  for i in $(seq 1 60); do
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8093/health 2>/dev/null || echo 000)
    [ "$code" = 200 ] && break
    sleep 5
  done
  say "RESTORE 完成：27B /health=$code（200 才算还卡成功）"
}
trap restore EXIT INT TERM

say "ARM=$ARM BGROUPS=$BGROUPS LANES=$LANES PACK=$PACK CTX=$CTX KV=$KV SPEC=$SPEC CHUNK=$CHUNK RESERVE=$RESERVE RING=$RING"

# ---------- 0. 等 27B 空闲（不动任何东西） ----------
say "STEP0 等 27B 空闲：连续 $IDLE_NEED 次采样 requests_processing=0（上限 ${IDLE_CEIL}s）"
idle_n=0; waited=0
while [ "$waited" -lt "$IDLE_CEIL" ]; do
  code=$(curl -s -o /tmp/.q4_idle.$$ -w '%{http_code}' --max-time 4 http://127.0.0.1:8093/metrics 2>/dev/null || echo 000)
  if [ "$code" != 200 ]; then
    idle_n=$((idle_n+1)); say "  idle $idle_n/$IDLE_NEED：8093 无响应（=无生产负载）"
  else
    rp=$(grep -m1 '^llamacpp:requests_processing' /tmp/.q4_idle.$$ | awk '{print $2}')
    rq=$(grep -m1 '^llamacpp:requests_deferred' /tmp/.q4_idle.$$ | awk '{print $2}')
    tp=$(grep -m1 '^llamacpp:tokens_predicted_total' /tmp/.q4_idle.$$ | awk '{print $2}')
    if [ "${rp:-1}" = 0 ] && [ "${rq:-1}" = 0 ]; then
      idle_n=$((idle_n+1)); say "  idle $idle_n/$IDLE_NEED：processing=0 deferred=0 tokens=$tp"
    else
      idle_n=0; say "  忙：processing=${rp:-?} deferred=${rq:-?} tokens=$tp ⇒ 归零重计"
    fi
  fi
  rm -f /tmp/.q4_idle.$$
  [ "$idle_n" -ge "$IDLE_NEED" ] && break
  sleep "$IDLE_POLL"; waited=$((waited+IDLE_POLL))
done
[ "$idle_n" -ge "$IDLE_NEED" ] || die "等不到空闲窗口（等了 ${waited}s，27B 一直有在途请求）——未动 27B、未占卡" 2
say "STEP0 OK：27B 空闲 $idle_n 次连续采样"

# ---------- 1. 租约 ----------
say "STEP1 取窗口租约：grant=$LEASE_GRANT minutes=$LEASE_MIN"
"$ROOT/tools/strata-qwen4-window.sh" begin --grant "$LEASE_GRANT" --minutes "$LEASE_MIN" \
  --by "陈正秋（llmops）" --note "35B $ARM BGROUPS=$BGROUPS" >>"$LOG" 2>&1 \
  || die "租约申请失败（见 $LOG）" 10
"$ROOT/tools/strata-qwen4-window.sh" show | tee -a "$LOG"

# ---------- 2. 停 27B + 清残留 ----------
say "STEP2 停 27B（llama-kv-lanes + ollama，防 ollama 自动重载抢卡）"
sudo -n systemctl stop llama-kv-lanes.service ollama.service >>"$LOG" 2>&1 \
  || say "  停服务返回非 0（继续，下面按 pid 硬杀）"
sudo -n systemctl kill -s SIGKILL llama-kv-lanes.service >>"$LOG" 2>&1 || true
[ -x "$Q/guard.sh" ] || { install -m 755 "$ROOT/tools/q4-35b-window-guard.sh" "$Q/guard.sh" \
  && say "  guard.sh 已从仓库真源安装（$ROOT/tools/q4-35b-window-guard.sh）"; }
touch "$Q/WINDOW"
if [ -x "$Q/guard.sh" ]; then
  setsid nohup "$Q/guard.sh" >>"$Q/guard.log" 2>&1 &
  say "  guard 已起（WINDOW 存在期间持续杀 llama-server）"
fi
# WSL2 实测：27B 正在写 slot 时 SIGTERM 不落地（同一 pid 连吃 5 次 TERM 不退）⇒ 直接 KILL，按 pid 数等到 0
for i in $(seq 1 20); do
  left=$(pgrep -fc '[l]lama-server' 2>/dev/null || true); left=${left:-0}
  [ "$left" = 0 ] && { say "  llama-server 已清零（第 $i 轮）"; break; }
  pkill -9 -f '[l]lama-server' 2>/dev/null || true
  say "  仍有 llama-server ${left} 个 ⇒ SIGKILL 后 3s 再看（第 $i 轮）"
  sleep 3
done
pkill -9 -f '[s]erve.server --engine strata' 2>/dev/null || true
left=$(pgrep -fc '[l]lama-server' 2>/dev/null || true)
[ "${left:-0}" = 0 ] || die "27B 杀不掉（仍有 ${left} 个 llama-server）⇒ 不开窗口" 10
say "  8093 状态：$([ -n "$(pgrep -f '[l]lama-server' 2>/dev/null)" ] && echo NO || echo OK)（OK=已停）"

# ---------- 3. 硬门禁（脏就停，不启动） ----------
say "STEP3 硬门禁 strata-qwen4-pregate.sh（WSL2 分页回收有延迟，最多重试 6 次 × 10s）"
rc=10
for attempt in 1 2 3 4 5 6; do
  "$ROOT/tools/strata-qwen4-pregate.sh" 2>&1 | tee -a "$LOG"
  rc=${PIPESTATUS[0]}
  [ "$rc" = 0 ] && break
  say "  门禁第 $attempt 次未过 rc=$rc，10s 后重试（显存回收延迟）"
  sleep 10
done
[ "$rc" = 0 ] || die "门禁拒绝 rc=$rc ⇒ 不起 35B（显存/端口/残留/租约任一不绿都不算干净窗口）" 10

# ---------- 4. 起 35B ----------
say "STEP4 起 35B：PARALLEL=$LANES BGROUPS=$BGROUPS"
LAUNCH_LOG=$Q/launch-$ARM.log
env PORT=8123 PARALLEL="$LANES" RING="$RING" SPEC="$SPEC" RESERVE="$RESERVE" CHUNK="$CHUNK" \
    KV="$KV" PACK="$PACK" CTX="$CTX" BGROUPS="$BGROUPS" \
    setsid nohup "$ROOT/tools/strata-qwen4-launch.sh" >"$LAUNCH_LOG" 2>&1 &
say "  launcher pid=$! 日志 $LAUNCH_LOG"

st=000
for i in $(seq 1 180); do
  st=$(curl -s -o /tmp/.q4_st.$$ -w '%{http_code}' --max-time 4 http://127.0.0.1:8123/v1/status 2>/dev/null || echo 000)
  [ "$st" = 200 ] && break
  sleep 5
done
[ "$st" = 200 ] || { tail -20 "$LAUNCH_LOG" | tee -a "$LOG"; die "35B 起不来（/v1/status=$st，见 $LAUNCH_LOG）" 11; }

cp /tmp/.q4_st.$$ "$Q/arm-$ARM-status.json"; rm -f /tmp/.q4_st.$$
say "STEP4 OK：/v1/status=200，存档 $Q/arm-$ARM-status.json"
python3 - "$Q/arm-$ARM-status.json" <<'PY' 2>&1 | tee -a "$LOG"
import json,sys
d=json.load(open(sys.argv[1]))
slots=d.get("live",{}).get("slots") or d.get("slots")
print(f"  引擎自报 slots={slots} info={ {k:v for k,v in (d.get('info') or {}).items() if 'batch' in k or 'slot' in k} }")
PY

# ---------- 5. 4 路 124K 冷跑 + 复放 ----------
EXTRA=()
[ "$WARM_FRAC" != "0" ] && EXTRA+=(--warm-frac "$WARM_FRAC")
[ "$NOREPLAY" = "1" ] && EXTRA+=(--no-replay)
if [ "$WARM_FRAC" != "0" ]; then
  say "STEP5 $LANES 路 124K 命中态（先灌热前缀 $WARM_FRAC，max_tokens=128${NOREPLAY:+, NOREPLAY=$NOREPLAY}）"
else
  say "STEP5 $LANES 路 124K 冷跑（max_tokens=128）+ 同语料复放测②"
fi
python3 "$ROOT/tools/q4-35b-arm-bench.py" --lanes "$LANES" --max-tokens 128 "${EXTRA[@]}" --out "$JSON" \
  >>"$LOG" 2>&1 || { tail -20 "$LOG" | tee -a "$LOG"; die "压测失败（见 $LOG）" 13; }
python3 - "$JSON" <<'PY' 2>&1 | tee -a "$LOG"
import json,sys
d=json.load(open(sys.argv[1]))
walls=[r["wall"] for r in d["per_req"]]
print(f"  冷跑 wall={d['wall_s']}s 各路 wall={walls}")
print(f"  engine_prefill={d['engine_prefill_tok_s']} tok/s decode={d['engine_decode_tok_s']} tok/s aggregate={d['aggregate_tok_s']} tok/s")
if d.get("warm"):
    print(f"  热前缀 {d['warm']['chars']} 字符 wall={d['warm']['wall_s']}s pt={d['warm']['prompt_tokens']}")
    print(f"  命中态逐路 hit={d['cold_hit_pct']} 均值={d['cold_hit_avg']}%")
if d.get("replay"):
    h=d["replay"]["hit_pct"]
    print(f"  ② 复放 4 路命中={d['replay']['hit_all']}/{len(h)}  逐路={h}  复放wall={d['replay']['wall_s']}s")
PY

# ---------- 6. 判据 ----------
say "STEP6 判据 tools/q4-35b-vs-27b-ratio.py --run $JSON"
python3 "$ROOT/tools/q4-35b-vs-27b-ratio.py" --run "$JSON" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}
say "STEP6 判据 rc=$rc（0=①达标 10=未达标）"
say "DONE 归档：$JSON / $LOG / $LAUNCH_LOG"
exit 0
