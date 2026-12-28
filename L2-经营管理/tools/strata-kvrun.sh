#!/bin/bash
# strata-kvrun.sh —— 最小单变量变体驱动器（停生产 → 起变体 → 固定 smoke → 恢复）
#
# 与 strata-ab.sh 的区别：
#   1) 参数是【覆盖】而非追加（把 args 里已有的 --kv int8 改成 q4_0），避免"取第一个还是最后一个"的不确定性；
#   2) 跑我自己的固定口径 smoke（strata-fixed-smoke.py），与窗口内基线完全同请求形状；
#   3) 恢复后校验 health 并跑一条 smoke。
#
# 用法: strata-kvrun.sh <变体名> <--key value>...
set -u
ROOT=/home/cx/src/Strata
PY=$ROOT/.venv/bin/python
OUT=/mnt/h/runbook/strata-ab
VAR=${1:?用法: strata-kvrun.sh <变体名> [--key value...]}; shift
CFG=$OUT/$VAR.json; ELOG=$OUT/$VAR.engine.log; SLOG=$OUT/$VAR.server.log

echo "--- 构建变体配置（覆盖模式）---"
python3 - "$ROOT/strata-q2_0.json" "$CFG" "$ELOG" "$@" <<'PY'
import json, sys
base, out, log, extra = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
d = json.load(open(base)); d['log'] = log
args = list(d['args'])
i = 0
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
kv = args[args.index('--kv') + 1] if '--kv' in args else '?'
print(f"  覆盖项: {' '.join(extra)} | 生效 --kv={kv} | args 长度={len(args)}")
PY

GPU_BIN=$(command -v nvidia-smi || echo /usr/lib/wsl/lib/nvidia-smi)
GF=$($GPU_BIN --query-gpu=memory.free --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' ')
echo "  启动前 GPU 空闲: ${GF:-?} MiB"

echo "--- 停生产实例（strata 是系统级单元，必须 sudo）---"
systemctl stop strata 2>/dev/null || true          # 无权限时失败，下面用 sudo 重来
sudo -n systemctl stop strata 2>&1 | sed 's/^/  /' || echo "  ⚠️ sudo 停单元失败"
sleep 3
# 三重校验：单元非 active + 端口 8080 空闲 + engine 进程消失（缺一不可）
echo "  校验停机状态…"
STOP_OK=0
for i in $(seq 1 40); do
  ACT=$(systemctl is-active strata 2>/dev/null)
  PORT=$(ss -ltn 2>/dev/null | grep -c ':8080')
  ENG=$(pgrep -fc 'engine/strata --serve' 2>/dev/null || echo 0)
  if [ "$ACT" != "active" ] && [ "$PORT" = "0" ] && [ "$ENG" = "0" ]; then STOP_OK=1; break; fi
  sleep 2
done
echo "  单元=$ACT 端口8080占用=$PORT engine进程=$ENG → 停机校验=$STOP_OK"
if [ "$STOP_OK" != 1 ]; then
  echo "  ❌ 未真正停机（可能是权限或残留）→ 中止变体，直接恢复生产"
  sudo -n systemctl start strata 2>/dev/null || systemctl start strata 2>/dev/null || true
  sleep 12
  curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 && echo "  生产已恢复" || echo "  ❌ 生产未恢复"
  exit 3
fi

echo "  等待显存回收（目标 ≥18000 MiB free）…"
GF=0
for i in $(seq 1 40); do
  GF=$($GPU_BIN --query-gpu=memory.free --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' ')
  [ -n "${GF:-}" ] && [ "$GF" -ge 18000 ] && break
  sleep 3
done
echo "  显存 free=${GF:-?} MiB"
if [ -z "${GF:-}" ] || [ "$GF" -lt 18000 ]; then
  echo "  ❌ 显存未回收（free=${GF:-?} < 18000）→ 中止变体，直接恢复生产"
  sudo -n systemctl start strata 2>/dev/null || systemctl start strata; sleep 12
  curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 && echo "  生产已恢复" || echo "  ❌ 生产未恢复"
  exit 3
fi

echo "--- 启动变体 ---"
cd "$ROOT"
: > "$SLOG"
STRATA_RESIDENT_HEADROOM_GIB=2.5 setsid nohup "$PY" serve/server.py --engine strata --config "$CFG" --port 8080 > "$SLOG" 2>&1 &
VPID=$!
OK=0
for i in $(seq 1 70); do
  curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 && { OK=1; break; }
  sleep 3
done
echo "  就绪=$OK（等约 $((i*3))s）"
if [ "$OK" = 0 ]; then
  echo "  ⚠️ 变体未就绪，server 日志尾部："; tail -20 "$SLOG"
  echo "--- 兜底恢复生产 ---"; kill -TERM -"$VPID" 2>/dev/null; sleep 3; systemctl start strata; sleep 12
  curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 && echo "  生产已恢复" || echo "  ❌ 生产未恢复"
  exit 4
fi
sleep 8
# 关键校验：确认现在服务的是【变体】而不是残留生产 —— 比对 /metrics 的 kv
WANT_KV=$(python3 -c "
import json;d=json.load(open('$CFG'));a=d['args'];print(a[a.index('--kv')+1] if '--kv' in a else '')")
GOT_KV=$(curl -s -m 6 http://127.0.0.1:8080/metrics 2>/dev/null | python3 -c "
import sys,json
try: print((json.load(sys.stdin).get('engine') or {}).get('kv'))
except Exception: print('')")
echo "  变体校验：期望 --kv=$WANT_KV，实际运行 kv=$GOT_KV"
if [ -n "$WANT_KV" ] && [ "$WANT_KV" != "$GOT_KV" ]; then
  echo "  ❌ 服务中的不是变体（kv 不符）→ 中止，恢复生产，不产出数据"
  kill -TERM -"$VPID" 2>/dev/null
  sudo -n systemctl start strata 2>/dev/null || systemctl start strata; sleep 12
  curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 && echo "  生产已恢复" || echo "  ❌ 生产未恢复"
  exit 6
fi

echo "--- 预热（丢弃，不计入测量）---"
curl -s -m 300 -o /dev/null -X POST http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"qwen3.8-flash-next-q2_0","messages":[{"role":"user","content":"预热"}],"max_tokens":64,"temperature":0}' 2>/dev/null
sleep 5

echo "--- 变体固定 smoke ---"
python3 /home/cx/dptest/tools/strata-fixed-smoke.py --tag "$VAR" --out "$OUT/fixed-$VAR.json"

echo "--- 恢复生产实例 ---"
kill -TERM -"$VPID" 2>/dev/null
for i in $(seq 1 20); do curl -sf -m 2 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 || break; sleep 2; done
sudo -n systemctl start strata 2>/dev/null || systemctl start strata
RESTORED=0
for i in $(seq 1 40); do
  curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 && { RESTORED=1; break; }
  sleep 3
done
echo "  生产恢复=$RESTORED（systemctl=$(systemctl is-active strata)）"
if [ "$RESTORED" = 1 ]; then
  echo "--- 恢复后固定 smoke（确认回到基线形状）---"
  python3 /home/cx/dptest/tools/strata-fixed-smoke.py --tag "restored-after-$VAR" --out "$OUT/fixed-restored.json"
else
  echo "  ⚠️ 生产未就绪，日志尾部："; journalctl -u strata -n 15 --no-pager 2>/dev/null | tail -8
  exit 5
fi
exit 0
