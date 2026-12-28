#!/bin/bash
# 套件2：Round 2 新识别的高价值变体（长上下文 decode 为主）
set -u
AB=/home/cx/dptest/tools/strata-ab.sh
OUT=/mnt/h/runbook/strata-ab
SUM=$OUT/SUITE2-SUMMARY.txt; : > "$SUM"
run_variant() {
  local name="$1"; shift; local envs="$1"; shift
  echo "### $name ($(date '+%F %T')) 参数: $* env: ${envs:-无}" | tee -a "$SUM"
  env IDLE_NEED=300 $envs bash "$AB" "$name" "$@" 2>&1 | tail -25 | tee -a "$OUT/$name.run.log"
  grep -aE "resident RAM|MiB of VRAM free|lendable slots|KV streaming|parked|restored|hit rate|Mlocked|MemAvailable" "$OUT/$name.metrics.txt" 2>/dev/null | head -10 | sed 's/^/    /' | tee -a "$SUM"
  echo "" | tee -a "$SUM"
}
echo "=== 套件2 启动（P8 仅作低优先参考；spec6 已按 ρ≈0 取消） $(date '+%F %T')（门禁：日志静默≥300s 且 serving=0）===" | tee -a "$SUM"
run_variant kvres131072 "" --kv-resident 131072
run_variant kvres-q4    "" --kv-resident 131072 --kv q4_0
run_variant kvres-ec    "" --kv-resident 131072 --expert-cache 10500 --expert-cache-per-layer
echo "=== 套件2 结束 $(date '+%F %T')；生产: $(systemctl is-active strata) ===" | tee -a "$SUM"
