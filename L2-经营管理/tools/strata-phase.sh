#!/bin/bash
# strata-phase.sh —— 单个测量相位（停生产 → 起目标配置 → 身份校验 → 预热丢弃 → smoke）
# 不再自动重启生产：由调用方（window-run）在全部相位跑完后统一恢复，保证两相位同条件冷启。
#
# 用法: strata-phase.sh <标签> <期望kv> <--key value>...
#   例: strata-phase.sh variant-q4 q4_0 --kv q4_0
#       strata-phase.sh baseline-int8 int8
set -u
ROOT=/home/cx/src/Strata
PY=$ROOT/.venv/bin/python
OUT=/mnt/h/runbook/strata-ab
TAG=${1:?用法: strata-phase.sh <标签> <期望kv> [--key value...]}; shift
WANT=${1:-}; shift || true
N=${N_REQ:-10}
CFG=$OUT/phase-$TAG.json; SLOG=$OUT/phase-$TAG.server.log

restore_prod() {
  echo "  [兜底] 恢复生产实例"
  sudo -n systemctl start strata 2>/dev/null || systemctl start strata 2>/dev/null || true
  for i in $(seq 1 30); do curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 && { echo "  生产已恢复"; return 0; }; sleep 3; done
  echo "  ❌ 生产未恢复"; return 1
}

echo "=== 相位 $TAG（期望 kv=$WANT，n=$N）==="
# ── 互斥预检：起 Strata 前必须过守卫（独立可执行、失败分类见 strata-mutex-gate.py）──
echo "  互斥预检（ollama 27B）…"
MUTEX_OUT=$(python3 "$ROOT/tools/strata-mutex-gate.py" 2>&1); MRC=$?
echo "  $MUTEX_OUT"
case $MRC in
  0) : ;;
  7) echo "  ⚠️ 互斥预检拒绝 → 不继续（与 Strata 争卡的风险无法排除）"
     echo "     处置：llm-switch strata（它先 unload_27b）或先 llm-switch off"
     exit 7 ;;
  *) echo "  ⚠️ 互斥预检自身异常（rc=$MRC）—— 未知状态绝不放行"; exit 3 ;;
esac
# 1) 构建配置（覆盖模式）
python3 - "$ROOT/strata-q2_0.json" "$CFG" "$OUT/phase-$TAG.engine.log" "$@" <<'PY'
import json, sys
base, out, log, extra = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
d = json.load(open(base)); d['log'] = log
args = list(d['args']); i = 0
while i < len(extra):
    k = extra[i]; v = None
    if i + 1 < len(extra) and not extra[i + 1].startswith('--'):
        v = extra[i + 1]; i += 1
    if k in args:
        j = args.index(k)
        if v is None:
            if j + 1 < len(args) and not args[j + 1].startswith('--'): del args[j + 1]
        else:
            if j + 1 < len(args) and not args[j + 1].startswith('--'): args[j + 1] = v
            else: args.insert(j + 1, v)
    else:
        args.append(k)
        if v is not None: args.append(v)
    i += 1
d['args'] = args
json.dump(d, open(out, 'w'), ensure_ascii=False, indent=1)
print("  配置就绪 --kv=%s args=%d" % (args[args.index('--kv') + 1] if '--kv' in args else '?', len(args)))
PY

# 2) 停生产 + 三重校验
echo "  停生产（sudo）…"
systemctl stop strata 2>/dev/null || true
sudo -n systemctl stop strata 2>&1 | sed 's/^/    /' || true
STOP_OK=0
for i in $(seq 1 40); do
  ACT=$(systemctl is-active strata 2>/dev/null); PORT=$(ss -ltn 2>/dev/null | grep -c ':8080')
  ENG=$(pgrep -f 'engine/strata --serve' 2>/dev/null | wc -l | tr -d ' ')
  [ "$ACT" != "active" ] && [ "$PORT" = "0" ] && [ "$ENG" = "0" ] && { STOP_OK=1; break; }
  sleep 2
done
echo "  停机校验: 单元=$ACT 端口=$PORT engine=$ENG → $STOP_OK"
[ "$STOP_OK" = 1 ] || { echo "  ❌ 未真正停机 → 中止"; restore_prod; exit 3; }

# 3) 起目标实例
cd "$ROOT"; : > "$SLOG"
STRATA_RESIDENT_HEADROOM_GIB=2.5 setsid nohup "$PY" serve/server.py --engine strata --config "$CFG" --port 8080 > "$SLOG" 2>&1 &
VPID=$!
OK=0
for i in $(seq 1 80); do curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 && { OK=1; break; }; sleep 3; done
echo "  就绪=$OK（等约 $((i*3))s）"
if [ "$OK" != 1 ]; then
  echo "  ❌ 实例未就绪，server 日志尾部："; tail -12 "$SLOG"
  kill -TERM -"$VPID" 2>/dev/null; restore_prod; exit 4
fi
sleep 8

# 4) 身份校验（必须真的是目标 kv，否则不产出数据）
GOT=$(curl -s -m 6 http://127.0.0.1:8080/metrics 2>/dev/null | python3 -c "
import sys,json
try: print((json.load(sys.stdin).get('engine') or {}).get('kv'))
except Exception: print('')")
echo "  身份校验: 期望=$WANT 实际=$GOT"
if [ -n "$WANT" ] && [ "$WANT" != "$GOT" ]; then
  echo "  ❌ 不是目标配置 → 中止，不产出数据"
  kill -TERM -"$VPID" 2>/dev/null; restore_prod; exit 6
fi

# 5) 预热 2 条（丢弃）
echo "  预热 2 条（丢弃）…"
for i in 1 2; do
  curl -s -m 300 -o /dev/null -X POST http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' \
    -d '{"model":"qwen3.8-flash-next-q2_0","messages":[{"role":"user","content":"预热"}],"max_tokens":64,"temperature":0}' 2>/dev/null
done
sleep 5

# 6) 固定口径 smoke（默认 n=10，同一 prompt/顺序/max_tokens）
echo "  固定 smoke n=$N …"
nohup python3 /home/cx/dptest/tools/strata-fixed-smoke.py --tag "$TAG" --out "$OUT/fixed-$TAG.json" --n "$N" > "$OUT/fixed-$TAG.log" 2>&1
tail -2 "$OUT/fixed-$TAG.log" | sed 's/^/    /'

# 7) 关掉本相位实例（不恢复生产，交给调用方）
echo "  关闭相位实例…"
kill -TERM -"$VPID" 2>/dev/null
for i in $(seq 1 40); do
  PORT=$(ss -ltn 2>/dev/null | grep -c ':8080'); ENG=$(pgrep -f 'engine/strata --serve' 2>/dev/null | wc -l | tr -d ' ')
  [ "$PORT" = "0" ] && [ "$ENG" = "0" ] && break
  sleep 2
done
echo "  相位 $TAG 结束（端口=$PORT engine=$ENG）"
exit 0
