#!/usr/bin/env bash
# ROLE: tool（35B-A3B vs QW27B 同条件对比 · 屏蔽业务流量 · 必复原）
#
# 总裁 2026-12-08 07:00 令：①测试屏蔽 DSH 业务流量 ②先单路再多路 ③35B 必须更快，不对就找原因
#
# 纪律：全程 drain（新请求 503）+ inflight=0 才开测；顺序固定 单路→四路；同一 slot 数比较；
#       每次跑前 cat 模型文件预热 page cache（否则 PLE 随机读盘会把数压成 1/17）。
# 退出码：0 全跑完 · 11 起不来（已复原）
set -uo pipefail
ROOT=/home/cx/dptest
Q=${Q:-/tmp/q4bench}
B=$ROOT/tools/q4-35b-llama-bench.py
C=$Q/long126k.txt
PORT=8096
BINDIR=/home/cx/llama-b13046-128
GGUF1=/mnt/wsl-models/qwen4-gguf/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf
GGUF2=/mnt/wsl-models/qwen4-gguf/Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf
O=$Q/ab-$(date +%H%M%S); mkdir -p "$O"; L=$O/run.log; : > "$L"
say(){ echo "[$(date '+%H:%M:%S')] $*" | tee -a "$L"; }
SRV=""
restore(){ local rc=$?
  say "RESTORE（rc=$rc）"
  [ -n "$SRV" ] && kill "$SRV" 2>/dev/null; sleep 3
  sudo -n systemctl start llama-kv-lanes.service >>/dev/null 2>&1
  for i in $(seq 1 40); do c=$(curl -s -o /dev/null -w '%{http_code}' -m 3 http://127.0.0.1:8093/health); [ "$c" = 200 ] && break; sleep 2; done
  say "RESTORE 8093=$c"
  systemctl --user start llama-8093-liveness.timer >/dev/null 2>&1 && say "RESTORE 看门狗已恢复"
  curl -s -m 3 -X POST http://127.0.0.1:8310/undrain >/dev/null && say "RESTORE 已接流"
  exit $rc; }
trap restore EXIT

warm(){ say "  预热 page cache: $(basename "$1")"; cat "$1" > /dev/null 2>&1; }
take_watchdog(){
  say "STEP-1 停 8093 看门狗（llama-8093-liveness.timer 每 60s 会把 27B 拉起来，必须静音）"
  systemctl --user stop llama-8093-liveness.timer >/dev/null 2>&1 && say "  看门狗已停" || say "  WARN 看门狗停不下来"; }
prepare_window(){
  say "STEP0 摘流 + 等在途归零（屏蔽 DSH 业务流量）"
  curl -s -m 3 -X POST http://127.0.0.1:8310/drain >/dev/null; say "  已 drain"
  for i in $(seq 1 30); do
    f=$(curl -s -m 3 http://127.0.0.1:8310/metrics 2>/dev/null | python3 -c "import sys,json;print(json.load(sys.stdin).get('inflight',0))" 2>/dev/null || echo 1)
    [ "$f" = "0" ] && { say "  inflight=0 确认"; return 0; }; sleep 3
  done
  say "  WARN inflight 未归零($f)，仍继续但数据需标注"; }
start35(){ # $1=np $2=ctx $3=ctk $4=ncmoe $5=tag
  [ -n "$SRV" ] && { kill "$SRV" 2>/dev/null; wait "$SRV" 2>/dev/null; SRV=""; sleep 3; }
  if curl -s -o /dev/null -m 2 http://127.0.0.1:8093/health; then
    say "  FATAL 8093 还活着，窗口不干净，拒绝起 35B"; return 1
  fi
  say "  起 35B[$5] np=$1 ctx=$2 KV=$3 ncmoe=$4"
  local args=(-m $GGUF1 --host 127.0.0.1 --port $PORT -c $2 -np $1 -ngl 99 -fa on
              -ctk $3 -ctv $3 -cram 6144 -ot "per_layer.*=CPU" --no-webui)
  [ "$4" -gt 0 ] && args+=(-ncmoe $4)
  LD_LIBRARY_PATH=$BINDIR $BINDIR/llama-server "${args[@]}" >>"$O/server-$5.log" 2>&1 & SRV=$!
  for i in $(seq 1 120); do
    curl -s -m 3 http://127.0.0.1:$PORT/props 2>/dev/null | grep -q Qwen4-35B-A3B && { say "  ready[$5]"; return 0; }
    kill -0 $SRV 2>/dev/null || { say "  起不来[$5]"; return 1; }; sleep 3; done
  return 1; }

take_watchdog
prepare_window

# ── 27B（生产配置 np=1，KV q8_0，带 spec draft-mtp）────────────────────────
if [ "${1:-}" != "--35b-only" ]; then
say "PHASE1 27B 单路"
M27=$(tr '\0' '\n' < /proc/$(pgrep -f "llama-server .*--port 8093" | head -1)/cmdline 2>/dev/null | grep -A1 '^--model$' | tail -1)
warm "$M27"
timeout 900 python3 $B --port 8093 --corpus $C --tokens 120000 --mode prefill --out $O/27b_single_prefill.json 2>&1 | tee -a "$L" | grep -E "PREFLOW"
timeout 900 python3 $B --port 8093 --corpus $C --mode decode --n-predict 256 --out $O/27b_single_decode.json 2>&1 | tee -a "$L" | grep -E "DECODE"
say "PHASE2 27B 四路（np=1 ⇒ 会排队，这正是要量的）"
timeout 1800 python3 $B --port 8093 --corpus $C --tokens 120000 --lanes 4 --mode prefill --out $O/27b_4_prefill.json 2>&1 | tee -a "$L" | grep -E "LANES4"
timeout 1800 python3 $B --port 8093 --corpus $C --lanes 4 --mode decode --n-predict 256 --out $O/27b_4_decode.json 2>&1 | tee -a "$L" | grep -E "LANES4"

fi   # --35b-only 结束 27B 段
say "PHASE3 停 27B，起 35B（np=1 单路同条件）"
sudo -n systemctl stop llama-kv-lanes.service >>/dev/null 2>&1; sleep 10
start35 1 131072 q8_0 0 "np1" || exit 11
warm $GGUF1; warm $GGUF2
say "PHASE4 35B 单路"
timeout 900 python3 $B --port $PORT --corpus $C --tokens 120000 --mode prefill --out $O/35b_single_prefill.json 2>&1 | tee -a "$L" | grep -E "PREFLOW|第"
timeout 900 python3 $B --port $PORT --corpus $C --mode decode --n-predict 256 --out $O/35b_single_decode.json 2>&1 | tee -a "$L" | grep -E "DECODE|第"
say "PHASE5 35B 四路（同一 np=1 服务：四路会排队；再单独起 np=4 看真并发）"
timeout 1800 python3 $B --port $PORT --corpus $C --tokens 120000 --lanes 4 --mode prefill --out $O/35b_4_prefill_np1.json 2>&1 | tee -a "$L" | grep -E "LANES4"
timeout 1800 python3 $B --port $PORT --corpus $C --lanes 4 --mode decode --n-predict 256 --out $O/35b_4_decode_np1.json 2>&1 | tee -a "$L" | grep -E "LANES4"

say "PHASE6 35B 真并发 np=4（KV q4_0 才装得下）"
start35 4 524288 q4_0 8 "np4" || { say "WARN np4 起不来，跳过"; }
if [ -n "$SRV" ]; then
  timeout 1800 python3 $B --port $PORT --corpus $C --tokens 120000 --lanes 4 --mode prefill --out $O/35b_4_prefill_np4.json 2>&1 | tee -a "$L" | grep -E "LANES4"
  timeout 1800 python3 $B --port $PORT --corpus $C --lanes 4 --mode decode --n-predict 256 --out $O/35b_4_decode_np4.json 2>&1 | tee -a "$L" | grep -E "LANES4"
fi
say "DONE 结果目录 $O"
exit 0
