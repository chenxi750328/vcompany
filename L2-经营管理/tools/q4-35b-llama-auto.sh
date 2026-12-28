#!/usr/bin/env bash
# ROLE: tool（Qwen4-35B-A3B × llama.cpp 自动窗口 · 有界 · 必复原）
#
# 为什么有这个东西：总裁 2026-12-07 23:00 令「下载好了之后你就自己停 27B 试吧」。
# 下载要跑两小时，不能靠人守着；本脚本从「等下载完成」一直管到「把 27B 还回去」。
#
# 链路：等分片齐 → 校验 sha256/GGUF 头 → 摘流 → 停 27B+ollama → 起 llama-server（自动降级重试）
#       → A 单路 128K 基线 → B 四路 128K q4_0 KV → C 换出/换回 → 【无论成败】复原 27B + 接流
#
# 用法：
#   tools/q4-35b-llama-auto.sh            # 全自动（等下载 → 跑 → 复原）
#   tools/q4-35b-llama-auto.sh --now      # 不等下载（分片已就绪时用）
# 环境：PORT=8094 Q=/tmp/q4bench CTX=131072 CRAM=16384
# 退出码：0 全通 · 2 分片未就绪 · 10 门禁拒绝 · 11 起不来 · 20/21/22 各阶段失败（仍已复原）
set -uo pipefail

ROOT=/home/cx/dptest
Q=${Q:-/tmp/q4bench}
PORT=${PORT:-8096}   # 8094 被 emb-server（bge-small-zh）占着，别撞
CTX=${CTX:-131072}
CRAM=${CRAM:-6144}   # 本机只有 35GB 内存：PLE 11.5GB 常驻 + ncmoe 专家 + cram 要一起塞得下
PROXY=${PROXY:-http://127.0.0.1:8310}
BINDIR=${BINDIR:-/home/cx/llama-b13046-26001}   # b11313 不认 tokenizer_pre="qwen4"，必须 b13046+
BIN=$BINDIR/llama-server
GGUF_DIR=/mnt/wsl-models/qwen4-gguf
M1=$GGUF_DIR/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf
M2=$GGUF_DIR/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf   # PLE 分片，与 IQ4_XS 的同名分片 sha256 相同（419b9385）
# 远端真值（hf-mirror tree API，2026-12-07 查）
SZ1=20516282464
SZ2=11520258240
SHA1_PREFIX=513d029c8c267ee0   # 取自钉住的 revision 85a51187（main 已更新，哈希会变）
SHA2_PREFIX=419b93856e79a6f2
TS=$(date '+%Y%m%d-%H%M%S')
OUT=$Q/auto-$TS
mkdir -p "$OUT"
LOG=$OUT/run.log
SRV_PID=""
STAGE="init"

say() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }

# ── 复原：任何退出路径都必须走完 ─────────────────────────────────────────────
restore() {
  local rc=$?
  say "RESTORE 开始（stage=$STAGE rc=$rc）"
  [ -n "$SRV_PID" ] && kill "$SRV_PID" 2>/dev/null && sleep 3
  pkill -f "llama-server .*--port $PORT" 2>/dev/null
  sleep 2
  sudo -n systemctl start llama-kv-lanes.service >>"$LOG" 2>&1 \
    && say "RESTORE 27B 已启动" || say "RESTORE 27B 启动失败（需人工）"
  for i in $(seq 1 30); do
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8093/health 2>/dev/null || echo 000)
    [ "$code" = "200" ] && break
    sleep 2
  done
  say "RESTORE 8093 /health=$code"
  curl -s -m 3 -X POST "$PROXY/undrain" >/dev/null 2>&1 \
    && say "RESTORE 已接流" || say "RESTORE /undrain 失败（需人工！）"
  say "RESTORE 完成"
  exit $rc
}
trap restore EXIT INT TERM

# ── 0. 等分片 + 校验 ────────────────────────────────────────────────────────
if [ "${1:-}" != "--now" ]; then
  say "STEP0 等下载：目标 $SZ1 + $SZ2 字节"
  for i in $(seq 1 480); do          # 最多等 8h
    s1=$(stat -c%s "$M1" 2>/dev/null || echo 0)
    s2=$(stat -c%s "$M2" 2>/dev/null || echo 0)
    alive=$(pgrep -cf "curl .*Qwen4-35B-A3B" 2>/dev/null || echo 0)
    if [ "$s1" -ge "$SZ1" ] && [ "$s2" -ge "$SZ2" ] && [ "$alive" -eq 0 ]; then
      say "  分片齐了：$s1 / $s2"; break
    fi
    [ $((i % 20)) -eq 0 ] && say "  等下载 $((i/12))min：$((s1/1000000))MB + $((s2/1000000))MB（约 $(python3 -c "print(f'{($s1+$s2)/32.04e9*100:.1f}')")%）"
    sleep 60
  done
fi
s1=$(stat -c%s "$M1" 2>/dev/null || echo 0); s2=$(stat -c%s "$M2" 2>/dev/null || echo 0)
if [ "$s1" -lt "$SZ1" ] || [ "$s2" -lt "$SZ2" ]; then
  say "FATAL 分片不齐（$s1 / $s2），不动任何东西"; exit 2
fi
head -c4 "$M1" | grep -q GGUF && head -c4 "$M2" | grep -q GGUF || { say "FATAL GGUF 头不对"; exit 2; }
say "STEP0.1 校验 sha256（各 20GB/11GB，约 2-4 分钟）"
h1=$(sha256sum "$M1" | cut -c1-16); h2=$(sha256sum "$M2" | cut -c1-16)
say "  shard1 $h1（期望 $SHA1_PREFIX）｜shard2 $h2（期望 $SHA2_PREFIX）"
[ "$h1" = "$SHA1_PREFIX" ] && [ "$h2" = "$SHA2_PREFIX" ] || { say "FATAL 哈希不符，拒绝用坏文件"; exit 2; }

# ── 1. 摘流 → 停 27B ───────────────────────────────────────────────────────
# 停 27B 前先看内存/显存余量：PLE 11.5GB 必须留在主机内存，不够就先别动生产
say "STEP0.9 资源预检（要算上停掉 27B 后能拿回的）"
avail=$(free -m | awk '/Mem:/{print $7}')
rss=$(ps -o rss= -p "$(pgrep -f 'llama-server .*--port 8093' | head -1)" 2>/dev/null | awk '{print int($1/1024)}')
rss=${rss:-0}
budget=$(( (avail + rss) / 1024 ))
say "  可用 ${avail}MB + 27B 占 ${rss}MB ⇒ 停掉后约 ${budget}GB（PLE 11.5GB 要常驻，门槛 16GB）"
if [ "$budget" -lt 16 ]; then
  say "FATAL 停掉 27B 后也只有 ${budget}GB，不够 PLE+专家，放弃本次窗口"
  exit 10
fi
STAGE=drain
say "STEP1 摘流 POST $PROXY/drain"
curl -s -m 5 -X POST "$PROXY/drain" >/dev/null 2>&1 && say "  已摘流" || say "  WARN 摘流失败，继续（会记录）"
for i in $(seq 1 40); do
  inflight=$(curl -s -m 3 "$PROXY/metrics" 2>/dev/null | python3 -c "import sys,json;print(json.load(sys.stdin).get('inflight',0))" 2>/dev/null || echo 0)
  [ "$inflight" = "0" ] && break; sleep 3
done
say "  inflight=$inflight"
say "STEP1.1 停 27B + ollama"
sudo -n systemctl stop llama-kv-lanes.service >>"$LOG" 2>&1
sudo -n systemctl stop ollama.service >>"$LOG" 2>&1 || true
for i in $(seq 1 20); do
  ss -ltn 2>/dev/null | grep -q ":8093 " || break; sleep 2
done
ss -ltn 2>/dev/null | grep -q ":8093 " && say "  WARN 8093 仍在监听" || say "  8093 已关闭"

# ── 2. 起 llama-server（带降级重试）─────────────────────────────────────────
start_server() {   # $1=ncmoe  $2=ctk  $3=ctv  $4=np  $5=ctx  $6=tag
  local ncmoe=$1 ctk=$2 ctv=$3 np=$4 ctx=$5 tag=$6
  local args=(-m "$M1" --host 127.0.0.1 --port "$PORT" -c "$ctx" -np "$np"
              -ngl 99 -fa on -ctk "$ctk" -ctv "$ctv" -cram "$CRAM"
              -ot "per_layer.*=CPU"
              --no-webui)
  [ "$ncmoe" -gt 0 ] && args+=(-ncmoe "$ncmoe")
  say "  start[$tag] ncmoe=$ncmoe ctk=$ctk ctv=$ctv np=$np ctx=$ctx"
  if ss -ltn 2>/dev/null | grep -q ":$PORT "; then
    say "  FATAL 端口 $PORT 已被占用（不是我们起的），换 PORT 再跑"; return 1
  fi
  LD_LIBRARY_PATH="$BINDIR" "$BIN" "${args[@]}" >>"$OUT/server-$tag.log" 2>&1 &
  SRV_PID=$!
  for i in $(seq 1 180); do           # 最多 15 分钟加载
    # 判据必须是「本模型的 props」，不能只看 /health —— 8094 上 emb-server 也回 {"ok":true}
    if curl -s --max-time 3 "http://127.0.0.1:$PORT/props" 2>/dev/null | grep -q "Qwen4-35B-A3B"; then
      # 防护：CUDA 后端没起来会静默退回 CPU，128K 预填能跑一小时——用显存占用一票否决
      vram=$(python3 "$ROOT/tools/gpu-check.py" 2>/dev/null | grep -oE '显存 [0-9]+/' | grep -oE '[0-9]+' | head -1)
      vram=${vram:-0}
      if [ "$vram" -lt 8000 ]; then
        say "  FALLBACK[$tag] 显存只用了 ${vram}MiB ⇒ CUDA 后端没起来（正在跑 CPU），否决这次启动"
        kill "$SRV_PID" 2>/dev/null; sleep 2; return 1
      fi
      say "  ready[$tag] pid=$SRV_PID vram=${vram}MiB"; return 0
    fi
    kill -0 "$SRV_PID" 2>/dev/null || { say "  进程已退出[$tag]"; tail -5 "$OUT/server-$tag.log" | tee -a "$LOG"; return 1; }
    sleep 5
  done
  say "  超时未 ready[$tag]"; return 1
}
stop_server() { [ -n "$SRV_PID" ] && kill "$SRV_PID" 2>/dev/null; wait "$SRV_PID" 2>/dev/null; SRV_PID=""; sleep 3; }

STAGE=A
say "STEP2 阶段A：单路 128K · KV q8_0 · 全专家上卡（失败则自动降级 ncmoe）"
ok=0
for ncmoe in 0 4 8 12; do
  start_server "$ncmoe" q8_0 q8_0 1 "$CTX" "A-ncmoe$ncmoe" && { ok=1; A_NCMOE=$ncmoe; break; }
  stop_server
done
[ "$ok" = "1" ] || { say "FATAL 阶段A 起不来"; exit 11; }
say "  A 用 ncmoe=$A_NCMOE"

# ── 3. 压测 ────────────────────────────────────────────────────────────────
STAGE=bench
CORPUS=$Q/long126k.txt
[ -f "$CORPUS" ] || { say "FATAL 缺语料 $CORPUS"; exit 12; }
say "STEP3 阶段A 压测：prefill/decode"
timeout 1800 python3 "$ROOT/tools/q4-35b-llama-bench.py" --port "$PORT" --corpus "$CORPUS" \
  --tokens 120000 --repeat 2 --out "$OUT/A.json" 2>&1 | tee -a "$LOG" | tail -20

STAGE=B
say "STEP4 阶段B：四路 128K · KV q4_0"
stop_server
ok=0
for ncmoe in 8 12 16 20; do
  start_server "$ncmoe" q4_0 q4_0 4 "$((CTX*4))" "B-ncmoe$ncmoe" && { ok=1; B_NCMOE=$ncmoe; break; }
  stop_server
done
if [ "$ok" = "1" ]; then
  say "  B 用 ncmoe=$B_NCMOE"
  timeout 1800 python3 "$ROOT/tools/q4-35b-llama-bench.py" --port "$PORT" --corpus "$CORPUS" \
    --tokens 120000 --lanes 4 --out "$OUT/B.json" 2>&1 | tee -a "$LOG" | tail -20
else
  say "  WARN 阶段B 起不来（4 路 128K 在这卡上可能装不下），跳过"
fi

STAGE=C
say "STEP5 阶段C：换出/换回（-cram $CRAM MiB）"
if [ "$ok" = "1" ]; then
  timeout 1800 python3 "$ROOT/tools/q4-35b-llama-bench.py" --port "$PORT" --corpus "$CORPUS" \
    --swap-test --out "$OUT/C.json" 2>&1 | tee -a "$LOG" | tail -25
else
  say "  跳过（B 未起）"
fi

STAGE=done
say "DONE 结果在 $OUT"
sed -n '1,40p' "$OUT/A.json" 2>/dev/null | tee -a "$LOG"
exit 0
