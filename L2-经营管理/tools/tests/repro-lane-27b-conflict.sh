#!/usr/bin/env bash
# repro-lane-27b-conflict.sh — 复现/回归用例（同一份，修前修后各跑一次）
#
# 缺陷：TSK-DEL-20261137
#   在 llama-kv-lanes(8093, 27B@128K) 已占卡的情况下，任何直连 11434 的请求
#   点名一个 27B 变体（如 qwen3.8:27b-16k）会在同一张 24G 卡上再加载第二个 27B。
#   gpu-mutex-enforcer 的判据只有 strata_serving()，从不检查 lane，
#   因此这种冲突无人处置；叠加 OLLAMA_KEEP_ALIVE=-1，第二个 27B 会长期常驻，
#   把两个进程都拖成页换（实测 lane 生成 25 -> 1.1 tok/s，持续 2h50m）。
#
# 判据（修前应失败 / 修后应通过）：
#   PASS = 触发后 45s 内 ollama 里的 27B 被卸载
#          且 reports/gpu-mutex-events.jsonl 新增一条 policy=lane-first 记录
#   FAIL = 45s 后 27B 仍在常驻 或 台账没有 lane-first 记录
#
# 定位：这是**真机演练**脚本，不是正式复现用例。
#   正式复现/回归用例 = tools/tests/test_gpu_mutex_lane.py（决策判据层，随时可跑、结果确定）。
#   本脚本要在「lane 空闲窗口」才能跑（需临时停 lane 腾出显存再加载 27B），
#   否则 ollama 会因为显存被 8093 占满而挂住不返回（实测 180s 超时、不落 /api/ps）。
#   演练步骤：停 lane → 加载 27b-16k → 起 lane → 观察 enforcer 20~40s 内是否按 lane-first 卸载。
#
# 用法： bash tools/tests/repro-lane-27b-conflict.sh [--json]      （lane 空闲时）
# 退出码：0 PASS / 1 FAIL / 2 环境不满足（不判定）

set -u
OLLAMA=http://127.0.0.1:11434
LANE_HEALTH=http://127.0.0.1:8093/health
LEDGER=/home/cx/dptest/reports/gpu-mutex-events.jsonl
MODEL=${MODEL:-qwen3.8:27b-16k}
WAIT_S=${WAIT_S:-45}
JSON=0
[[ "${1:-}" == "--json" ]] && JSON=1

say() { [[ $JSON -eq 1 ]] || printf '%s\n' "$*"; }

env_ok() {
  local lane ollama
  lane=$(systemctl is-active llama-kv-lanes 2>/dev/null || true)
  ollama=$(curl -s -m 3 "$OLLAMA/api/tags" >/dev/null 2>&1 && echo up || echo down)
  if [[ "$lane" != "active" ]]; then say "[env] llama-kv-lanes=$lane（需要 active）"; return 2; fi
  if [[ "$ollama" != "up" ]]; then say "[env] ollama 不可达"; return 2; fi
  if ! curl -sf -m 3 "$LANE_HEALTH" >/dev/null 2>&1; then say "[env] 8093 lane /health 不通"; return 2; fi
  return 0
}

resident_27b() {
  curl -s -m 5 "$OLLAMA/api/ps" 2>/dev/null | python3 -c '
import json,sys
try: d=json.load(sys.stdin)
except Exception: print(""); raise SystemExit
print(",".join(m.get("name","") for m in (d.get("models") or []) if "27b" in (m.get("name") or "")))
'
}

unload_all_27b() {
  for m in qwen3.8:27b qwen3.8:27b-16k qwen3.8:27b-32k qwen3.8:27b-64k qwen3.8:27b-96k qwen3.8:27b-128k qwen3.8:27b-256k; do
    curl -s -m 20 "$OLLAMA/api/generate" -d "{\"model\":\"$m\",\"keep_alive\":0}" >/dev/null 2>&1
  done
}

env_ok || exit 2

say "[1/5] 清场：卸载 ollama 侧所有 27B"
unload_all_27b
sleep 2
before=$(resident_27b)
if [[ -n "$before" ]]; then say "[1/5] FAIL 清场失败，仍常驻: $before"; exit 2; fi
say "      清场完成（ollama 27B = 空）"

ledger_before=$(wc -l < "$LEDGER" 2>/dev/null || echo 0)
lane0=$(curl -s -m 5 http://127.0.0.1:8093/slots 2>/dev/null | python3 -c 'import json,sys;d=json.load(sys.stdin);print(d[0]["n_ctx"] if isinstance(d,list) and d else "?")' 2>/dev/null || echo "?")

say "[2/5] 触发：直连 11434 点名 $MODEL（keep_alive=-1，模拟现场旁路）"
t0=$(date +%s)
resp=$(curl -s -m 180 "$OLLAMA/api/generate" \
  -d "{\"model\":\"$MODEL\",\"prompt\":\"hi\",\"stream\":false,\"keep_alive\":-1,\"options\":{\"num_predict\":1}}" 2>/dev/null)
t1=$(date +%s)
loaded=$(resident_27b)
say "      触发耗时 $((t1-t0))s；加载后 ollama 27B = ${loaded:-空}；lane n_ctx=$lane0"
if [[ -z "$loaded" ]]; then
  say "[2/5] 未加载（可能是模型不存在）——环境不满足，按不判定处理"
  exit 2
fi

say "[3/5] 观察 ${WAIT_S}s：看 enforcer 是否处置（修前：不会）"
unloaded_at=""
elapsed=0
while [[ $elapsed -lt $WAIT_S ]]; do
  sleep 5; elapsed=$((elapsed+5))
  now=$(resident_27b)
  say "      +${elapsed}s ollama 27B = ${now:-空}"
  if [[ -z "$now" ]]; then unloaded_at=$elapsed; break; fi
done

say "[4/5] 检查台账（$LEDGER）"
lane_rec=$(tail -n +$((ledger_before+1)) "$LEDGER" 2>/dev/null | grep -c 'lane-first' || true)
prov_rec=$(tail -n +$((ledger_before+1)) "$LEDGER" 2>/dev/null | grep -c '"client"' || true)
say "      新增 lane-first 记录=$lane_rec  含 client 溯源记录=$prov_rec"

say "[5/5] 清场"
unload_all_27b
final=$(resident_27b)

rc=1; verdict=FAIL
if [[ -n "$unloaded_at" && "$lane_rec" -ge 1 ]]; then rc=0; verdict=PASS; fi

if [[ $JSON -eq 1 ]]; then
  printf '{"case":"repro-lane-27b-conflict","verdict":"%s","model":"%s","trigger_secs":%d,"unloaded_at_secs":%s,"lane_first_records":%d,"client_trace_records":%d,"left_loaded":"%s"}\n' \
    "$verdict" "$MODEL" "$((t1-t0))" "${unloaded_at:-null}" "$lane_rec" "$prov_rec" "${final:-}"
else
  printf '[verdict] %s  unloaded_at=%ss  lane-first=%s  client=%s  left=%s\n' \
    "$verdict" "${unloaded_at:-none}" "$lane_rec" "$prov_rec" "${final:-empty}"
fi
exit $rc
