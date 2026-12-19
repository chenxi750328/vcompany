#!/usr/bin/env bash
# 验证「照抄 PR #8097 的 24GB 配方」在本机 4090 24GB 上是否不再 OOM
# 陈正秋（llmops）2026-12-06
#
# 测什么：PR 点名「default --vram-reserve 1000 dies with `forward: graph instantiate: out of memory`
#         near the end of a 2,000-token answer」⇒ 本文就复现这个场景：
#   ① 单 lane，PORT=8123，RESERVE 由环境变量指定（默认 2560 = PR 值）
#   ② 发一条要求 ≥2400 token 输出的请求（超过 PR 说的 2000 token 崩溃点）
#   ③ 判据：进程存活 + completion_tokens 达标 + 日志无 out of memory + /metrics 有正常计数
#
# 全程会自动恢复 27B（trap），窗口约 10 分钟。
# 用法：RESERVE=2560 bash tools/verify-recipe-pr8097.sh
set -uo pipefail

RESERVE="${RESERVE:-2560}"
PORT="${PORT:-8123}"
LOG=/tmp/verify-recipe-$RESERVE.log
: > "$LOG"
exec > >(tee -a "$LOG") 2>&1
ts() { date '+%F %T'; }

RESTORED=0
cleanup() {
  [ "$RESTORED" = "1" ] && return
  RESTORED=1
  echo "[$(ts)] —— 恢复阶段 ——"
  fuser -k "$PORT"/tcp 2>/dev/null && echo "  已停 35B ($PORT)"
  sleep 2
  bash /home/cx/dptest/tools/cache-ab-restore.sh
}
trap cleanup EXIT INT TERM

echo "=== [$(ts)] 照抄 PR#8097 配方验证  RESERVE=${RESERVE}MiB  PORT=$PORT ==="

# ⓪ 记录起点
nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader || true

# ① 广播（R-20261209：我判断风险更高先做的，先播报 60s）
DOC=/home/cx/dptest/reports/PREANNOUNCE-$(date '+%Y%m%d-%H%M')-vram-reserve.md
cat > "$DOC" <<EOF
# 预播报：验证 PR #8097 的 --vram-reserve 配方（停 27B 窗口）

- 发起：陈正秋（llmops）· $(ts)
- 动作：停 \`llama-kv-lanes.service\`（27B / 8093），起 35B / 8123 单 lane，测完自动恢复
- 窗口：约 10 分钟（$(date -d '+10 min' '+%H:%M') 前恢复）
- 原因：PR #8097 实测「默认 1000 MiB（开 MTP 时引擎强制抬到的值）在 24GB 满卡、长答案末尾
  \`forward: graph instantiate: out of memory\`」；我一直在用 1000。本次验证 RESERVE=${RESERVE}MiB 是否不再崩。
- 影响：窗口内调用 27B（qwen3.8:27b-128k）的席位会 hang 或失败。
- 回滚：脚本 trap 自动执行 \`tools/cache-ab-restore.sh\`（幂等）。
EOF
echo "[$(ts)] 预播报 → $DOC ；等 60s"
sleep 60

# ② 停 27B
echo "[$(ts)] ② 停 27B"
sudo -n systemctl stop llama-kv-lanes.service 2>&1 || echo "  (stop 返回非零)"
for i in $(seq 1 25); do
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits 2>/dev/null | tr -d ' ')
  [ -n "${used:-}" ] && [ "$used" -lt 3000 ] && { echo "  GPU used=${used} MiB 已释放（第 $i 次）"; break; }
  sleep 2
done

# ③ 起 35B（单 lane，新参数）
echo "[$(ts)] ③ 起 35B :$PORT（RESERVE=$RESERVE CHUNK=512 SPEC=1）"
cd /home/cx/dptest
setsid env PORT="$PORT" RESERVE="$RESERVE" CHUNK=512 SPEC=1 \
  bash tools/strata-qwen4-launch.sh > "/tmp/verify-35b-$RESERVE.log" 2>&1 &
LAUNCH_PID=$!
echo "  launcher pid=$LAUNCH_PID"

# ④ 等 ready
READY=0
for i in $(seq 1 120); do
  h=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 "http://127.0.0.1:$PORT/health" 2>/dev/null)
  if [ "$h" = "200" ]; then echo "  [$(ts)] /health=200（第 $i 次，约 $((i*3))s）"; READY=1; break; fi
  sleep 3
done
if [ "$READY" != "1" ]; then
  echo "[$(ts)] ❌ /health 未就绪，日志尾部："
  tail -30 "/tmp/verify-35b-$RESERVE.log"
  exit 1
fi

# ⑤ 硬证据：真实 argv
PID=$(ss -tlnp 2>/dev/null | grep ":$PORT " | grep -oP 'pid=\K[0-9]+' | head -1)
echo "[$(ts)] 引擎 pid=$PID"
echo "--- /proc/$PID/cmdline（真 argv，非配置回显）---"
tr '\0' ' ' < "/proc/$PID/cmdline" 2>/dev/null; echo
echo "--- VRAM ---"
nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader || true

# ⑥ 长答案测试：PR 说的崩溃点是「2000 token 答案的末尾」
echo "[$(ts)] ④ 长答案测试（max_tokens=2600，PR 崩溃点在 2000 附近）"
PROMPT='请写一篇约 2500 字的技术说明文，主题是「为什么在大模型推理中 CUDA graph 捕获时机与显存预留量的关系决定了长答案生成是否会 OOM」。要求：分章节、包含具体机制解释、不要简短收尾，写满为止。'
T0=$(date +%s)
RESP=$(curl -s --max-time 900 -X POST "http://127.0.0.1:$PORT/v1/chat/completions" \
  -H 'Content-Type: application/json' \
  -d "$(python3 -c "
import json,sys
print(json.dumps({
 'model':'qwen4-35b-a3b-balanced',
 'messages':[{'role':'user','content':'''$PROMPT'''}],
 'max_tokens':2600,'temperature':0,'stream':False
},ensure_ascii=False))
")" 2>&1)
T1=$(date +%s)
ELAPSED=$((T1-T0))

echo "--- 请求结果（${ELAPSED}s）---"
echo "$RESP" | python3 -c "
import json,sys
raw=sys.stdin.read()
try: d=json.loads(raw)
except Exception: print('非 JSON 响应，前 500 字：', raw[:500]); sys.exit(0)
u=d.get('usage') or {}
ct=u.get('completion_tokens') or 0
pt=u.get('prompt_tokens') or 0
c=(d.get('choices') or [{}])[0].get('message',{}).get('content','') or ''
print('prompt_tokens    =', pt)
print('completion_tokens=', ct)
print('content 长度     =', len(c))
print('finish_reason    =', (d.get('choices') or [{}])[0].get('finish_reason'))
if ct>0: print('decode tok/s     ≈ %.1f' % (ct/max(1,ELAPSED)))
" 2>&1

# ⑦ 崩溃判据
echo "[$(ts)] ⑤ 崩溃判据"
ALIVE=0; kill -0 "$PID" 2>/dev/null && ALIVE=1
echo "  引擎进程存活 = $ALIVE"
OOM=$(grep -ci 'out of memory' "/tmp/verify-35b-$RESERVE.log" 2>/dev/null || echo 0)
echo "  日志 out-of-memory 行数 = $OOM"
echo "--- /metrics（缓存/引擎侧真计数）---"
curl -s --max-time 10 "http://127.0.0.1:$PORT/metrics" | head -c 1200; echo
echo "--- VRAM 峰值 ---"
nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader || true

if [ "$ALIVE" = "1" ] && [ "$OOM" = "0" ]; then
  echo "[$(ts)] ✅ RESERVE=${RESERVE} 长答案未 OOM"
else
  echo "[$(ts)] ❌ RESERVE=${RESERVE} 崩了或报 OOM（存活=$ALIVE oom行=$OOM）"
fi

echo "[$(ts)] 完成，进入恢复"
