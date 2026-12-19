#!/bin/bash
# Strata 优化 A/B 驱动：跑一个配置变体 → 采集指标 → 恢复生产实例
# 用法: strata-ab.sh <变体名> [追加到 args 的参数...]
#   例: strata-ab.sh baseline
#       strata-ab.sh kv-q4    --kv q4_0
#       strata-ab.sh eperlayer --expert-cache-per-layer
#       strata-ab.sh pf16k    --prefill auto:16384
set -u
ROOT=/home/cx/src/Strata
OUT=/mnt/h/runbook/strata-ab
PY=$ROOT/.venv/bin/python
VAR=${1:?用法: strata-ab.sh <变体名> [额外参数...]}; shift
EXTRA=("$@")
mkdir -p "$OUT"
CFG=$OUT/$VAR.json; ELOG=$OUT/$VAR.engine.log; SLOG=$OUT/$VAR.server.log
SMOKE=$OUT/$VAR.smoke.txt; RESULT=$OUT/$VAR.metrics.txt

restore() {
  echo "--- 恢复生产实例 ---"
  [ -n "${VPID:-}" ] && kill -TERM -"$VPID" 2>/dev/null
  for i in $(seq 1 20); do curl -sf -m 2 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 || break; sleep 2; done
  systemctl start strata 2>/dev/null
  for i in $(seq 1 40); do curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 && { echo "  生产实例已就绪（$(systemctl is-active strata)）"; return; }; sleep 3; done
  echo "  ⚠️ 生产实例未在 2 分钟内就绪，请检查 systemctl status strata"
}
trap restore EXIT


# ---- 空闲门禁：绝不在有在飞请求时重启（可用 FORCE=1 跳过）----
wait_idle() {
  local need=${1:-${IDLE_NEED:-60}} i quiet srv
  for i in $(seq 1 120); do
    quiet=$(( $(date +%s) - $(stat -c %Y /home/cx/src/Strata/strata-q2_0.log) ))
    srv=$(curl -s -m 4 http://127.0.0.1:8080/v1/status 2>/dev/null | python3 -c "import sys,json;print((json.load(sys.stdin).get('concurrency') or {}).get('serving',0))" 2>/dev/null || echo 0)
    if [ "$quiet" -ge "$need" ] && [ "${srv:-0}" = "0" ]; then echo "  空闲门禁通过（日志静默 ${quiet}s, serving=0）"; return 0; fi
    echo "  等待空闲窗口：静默 ${quiet}s / 需 ${need}s, serving=${srv}（第 $i 次）"
    sleep 15
  done
  echo "  ⚠️ 30 分钟内未等到空闲窗口"; return 1
}
if [ "${FORCE:-0}" != "1" ]; then wait_idle "${IDLE_NEED:-60}" || exit 5; fi

echo "=== 变体 $VAR  $(date '+%F %T') ==="
EXTRA_JSON=$(printf '%s\n' "${EXTRA[@]-}" | grep -v '^$' | python3 -c 'import sys,json;print(json.dumps([l.rstrip() for l in sys.stdin]))')
python3 - "$ROOT/strata-q2_0.json" "$CFG" "$ELOG" "$EXTRA_JSON" <<'PY'
import json,sys
base,out,log,extra=sys.argv[1],sys.argv[2],sys.argv[3],json.loads(sys.argv[4])
d=json.load(open(base)); d['log']=log; d['args']=list(d['args'])+extra
json.dump(d,open(out,'w'),ensure_ascii=False,indent=1)
print("  变体附加参数:", " ".join(extra) if extra else "(基线：与生产配置一致)")
PY

GPU_BIN=$(command -v nvidia-smi || echo /usr/lib/wsl/lib/nvidia-smi)
gf=$($GPU_BIN --query-gpu=memory.free --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' ')
echo "  启动前 GPU 空闲: ${gf:-?} MiB"
if [ "${gf:-0}" -lt 18000 ]; then echo "  ⚠️ 显存不足 18 GB（可能有别的模型占卡）→ 中止，不测"; exit 3; fi

echo "--- 停生产实例 ---"; systemctl stop strata; sleep 4
: > "$ELOG"
echo "--- 启动变体（headroom=2.5，与 drop-in 一致）---"
cd "$ROOT"
if [ "${MLOCK:-0}" = "1" ]; then
  sudo -n prlimit --memlock=unlimited:unlimited --pid $$ 2>/dev/null && echo "  已放开锁页上限（prlimit memlock=unlimited）" || echo "  ⚠️ prlimit 失败，mlock 变体可能无效"
fi
STRATA_RESIDENT_HEADROOM_GIB=2.5 setsid nohup "$PY" serve/server.py --engine strata --config "$CFG" --port 8080 > "$SLOG" 2>&1 &
VPID=$!
ok=0
for i in $(seq 1 70); do
  curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 && { ok=1; break; }
  sleep 3
done
echo "  就绪=$ok（等了约 $((i*3)) 秒）"
[ "$ok" = 0 ] && { echo "  ⚠️ 变体未就绪，日志尾部："; tail -15 "$SLOG"; exit 4; }
sleep 8

echo "--- 采集启动指标 ---"
LOG="$ELOG"; [ -s "$ELOG" ] || LOG="$SLOG"
{
  echo "### 变体 $VAR  时间 $(date '+%F %T')  参数: ${EXTRA[*]:-(基线)}"
  echo "-- 启动/驻留 --"
  grep -aoE "KV streaming: [0-9]+ of [0-9]+ cells per QSA layer in VRAM, the K/V in [0-9.]+ GiB of pinned RAM" "$LOG" | tail -1
  grep -aoE "resident RAM: [0-9.]+ GiB of experts in RAM, [0-9]+ exchanged with the VRAM tier, [0-9]+ blob reads from the file" "$LOG" | tail -1
  grep -aoE "[0-9]+ of the prompt path's [0-9]+ lendable slots keep their experts in RAM too" "$LOG" | tail -1
  grep -aoE "[0-9]+ MiB of VRAM free with everything loaded[^\"]*" "$LOG" | tail -1
  grep -aoE "draft layer loaded, [0-9]+ MiB of VRAM \(experts [0-9]+, dense [0-9]+\)" "$LOG" | tail -1
  grep -aoE "INFO context=[0-9]+ kv=[a-z0-9_]+ kv_resident=[0-9]+ expert_slots=[0-9]+ expert_cache_mib=[0-9]+.*" "$LOG" | tail -1
  grep -aoE "expert cache[^\"]{0,80}" "$LOG" | tail -2
  echo "-- guest 内存 --"
  free -m | sed -n '2,3p'
  grep -E "^(MemAvailable|Shmem|Cached|Mlocked):" /proc/meminfo
  echo "引擎 Mlocked: $(grep -m1 VmLck /proc/$(pgrep -x strata | head -1)/status 2>/dev/null)"
  echo "-- GPU --"
  "$GPU_BIN" --query-gpu=memory.used,memory.free,temperature.gpu,power.draw --format=csv,noheader 2>/dev/null
} > "$RESULT" 2>&1
cat "$RESULT" | sed 's/^/    /'

echo "--- smoke test（标准负载，约 1-2 分钟）---"
timeout 900 python3 /home/cx/dptest/tools/strata-smoke-test.py > "$SMOKE" 2>&1
sed 's/^/    /' "$SMOKE" | tail -20

echo "--- 采集运行后指标（命中率/接受率/显存）---"
{
  echo "-- 运行后 --"
  echo "命中率(全场): $(grep -aoE 'decode expert cache hit rate: [0-9.]+%' "$LOG" | awk -F': ' '{print $2}' | sed 's/%//' | awk '{s+=$1;n++} END{if(n)printf "%.1f%% (n=%d)", s/n, n}')"
  echo "接受率: $(grep -aoE 'drafts accepted [0-9]+ of [0-9]+' "$LOG" | tail -20 | awk '{a+=$3;t+=$5} END{if(t)printf "%.1f%% (%d/%d)", 100*a/t, a, t}')"
  grep -aoE "prefill: [0-9.]+ tok/s|[0-9.]+ tok/s" "$SMOKE" 2>/dev/null | tail -3
  echo "blob reads 末值: $(grep -aoE '[0-9]+ blob reads from the file' "$LOG" | tail -1)"
  grep -aoE "[0-9]+ MiB of VRAM free with everything loaded" "$LOG" | tail -1
  free -m | sed -n '2p'
} >> "$RESULT" 2>&1
tail -6 "$RESULT" | sed 's/^/    /'
echo "=== 变体 $VAR 完成，结果: $RESULT ==="
