#!/bin/bash
# Strata 优化 A/B 套件：等空闲窗口 → 依次跑各变体 → 汇总 → 恢复生产
# 用法: setsid nohup bash tools/strata-ab-suite.sh > /mnt/h/runbook/strata-ab/suite.log 2>&1 &
# 变体清单（名字|附加参数|环境变量）
set -u
AB=/home/cx/dptest/tools/strata-ab.sh
OUT=/mnt/h/runbook/strata-ab
mkdir -p "$OUT"
SUM=$OUT/SUITE-SUMMARY.txt
: > "$SUM"

run_variant() {
  local name="$1"; shift
  local envs="$1"; shift
  envs="IDLE_NEED=300 ${envs}"   # 要求日志静默≥5 分钟才动生产实例
  echo "### $name  ($(date '+%F %T'))  参数: $*  env: ${envs:-无}" | tee -a "$SUM"
  if [ -n "$envs" ]; then env $envs bash "$AB" "$name" "$@" 2>&1 | tail -30 | tee -a "$OUT/$name.run.log"
  else bash "$AB" "$name" "$@" 2>&1 | tail -30 | tee -a "$OUT/$name.run.log"; fi
  local rc=${PIPESTATUS[0]}
  {
    echo "  → rc=$rc"
    grep -aE "resident RAM|MiB of VRAM free|lendable slots|KV streaming|parked|restored|hit rate|drafts accepted|Mlocked|MemAvailable|Swap" "$OUT/$name.metrics.txt" 2>/dev/null | head -12 | sed 's/^/    /'
    echo "  smoke:"
    grep -aE "tok/s|TTFT|缓存" "$OUT/$name.smoke.txt" 2>/dev/null | head -10 | sed 's/^/    /'
  } | tee -a "$SUM"
  echo "" | tee -a "$SUM"
  [ -x "${NOTIFY:-/home/cx/dptest/tools/notify.sh}" ] && "${NOTIFY:-/home/cx/dptest/tools/notify.sh}" "Strata A/B: $name" "rc=$rc（rc=5 表示等不到静默窗口被跳过）" >/dev/null 2>&1 || true
}

NOTIFY=/home/cx/dptest/tools/notify.sh
echo "=== Strata A/B 套件启动 $(date '+%F %T') ===" | tee -a "$SUM"
[ -x "$NOTIFY" ] && "$NOTIFY" "Strata A/B 开始" "套件已启动，等待静默窗口（门禁: 静默≥300s 且 serving=0）" >/dev/null 2>&1 || true
echo "  注意：每个变体会停/起生产实例一次；门禁要求日志静默≥300s 且 serving=0（保护在跑的会话）" | tee -a "$SUM"

# 按 Round 3 实测弹性重排：P1(命中率 ρ=+0.721) 优先，M1 次之（restore_ms ρ=-0.313）
# 1) P1：吃掉空闲显存 → 命中率↑（VRAM +3.86 GiB）
run_variant ecache12800 "" --expert-cache 12800
# 2) P1 极限：VRAM 用满（+4.36 GiB ≈ +3300 槽）
run_variant ecache13200 "" --expert-cache 13200
# 3) M1：KV 4bit（快照减半 → restore 更快；RAM 减半）
run_variant kv-q4 "" --kv q4_0
# 4) P1+M1+P7 组合（锁页保护命中率）
run_variant combo "MLOCK=1" --expert-cache 12800 --kv q4_0
# 5) M2：会话缓存 24 GiB（消除 evictions）
run_variant ccache24g "" --conversation-cache-mib 24576
# 6) P2：专家槽按层分配（零内存，配套 P1）
run_variant eperlayer "" --expert-cache 12800 --expert-cache-per-layer

echo "=== 套件结束 $(date '+%F %T')；汇总见 $SUM ===" | tee -a "$SUM"
[ -x "$NOTIFY" ] && "$NOTIFY" "Strata A/B 结束" "全部变体跑完，汇总见 $SUM" >/dev/null 2>&1 || true
echo "  生产实例状态: $(systemctl is-active strata)" | tee -a "$SUM"
