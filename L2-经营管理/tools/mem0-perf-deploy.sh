#!/usr/bin/env bash
# TSK-DEL-0341 一键部署 + 验收 + 自动回滚（mem0 /search 优化）
# 用法: bash tools/mem0-perf-deploy.sh [--dry]
set -uo pipefail
cd /home/cx/dptest || exit 2

NEW=tools/mem0-api.py
BAK=tools/mem0-api.py.bak-20261118-0341
EVID=reports/evidence
STAMP=$(date +%Y%m%d-%H%M%S)
SVC=mem0-api.service

log(){ echo "[$(date +%H:%M:%S)] $*"; }
health(){ curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8766/health 2>/dev/null; }

[ -f "$BAK" ] || { log "缺备份 $BAK，拒绝执行"; exit 2; }
python3 -c "import ast;ast.parse(open('$NEW').read())" || { log "语法预检失败，不部署"; exit 2; }

if [ "${1:-}" = "--dry" ]; then
  log "dry-run：语法通过、备份在位，可部署"; exit 0
fi

# 部署前基线（若已有基线则跳过，节省时间）
if [ ! -f "$EVID/mem0-perf-baseline-20261118.json" ]; then
  log "跑部署前基线…"
  python3 tools/mem0-perf-repro.py --n 10 --timeout 60 --out "$EVID/mem0-perf-baseline-$STAMP.json" || true
fi

log "重启 $SVC …"
systemctl --user restart "$SVC"
for i in $(seq 1 20); do
  sleep 1
  [ "$(health)" = "200" ] && break
done
H=$(health)
if [ "$H" != "200" ]; then
  log "健康检查失败($H) → 立即回滚"
  cp -p "$BAK" "$NEW"; systemctl --user restart "$SVC"; sleep 5
  log "回滚后 health=$(health)"; exit 3
fi
log "health OK"

log "验收：20 次 /list + /search …"
python3 tools/mem0-perf-repro.py --n 20 --timeout 60 --out "$EVID/mem0-perf-after-$STAMP.json"
RC=$?

if [ $RC -ne 0 ]; then
  log "验收未达标 → 回滚"
  cp -p "$BAK" "$NEW"; systemctl --user restart "$SVC"; sleep 5
  log "回滚完成 health=$(health)；结果见 $EVID/mem0-perf-after-$STAMP.json"
  exit 4
fi

log "验收达标，跑回归…"
bash tests/run-all.sh > "$EVID/mem0-perf-regression-$STAMP.log" 2>&1
R1=$?
node plugins/dsh-memory-mem0/test-recall.mjs > "$EVID/mem0-perf-recall-$STAMP.log" 2>&1
R2=$?
log "run-all rc=$R1  test-recall rc=$R2"
if [ $R1 -ne 0 ] || [ $R2 -ne 0 ]; then
  log "回归失败 → 回滚（保留日志）"
  cp -p "$BAK" "$NEW"; systemctl --user restart "$SVC"; sleep 5
  exit 5
fi
log "全部通过 ✅  结果: $EVID/mem0-perf-after-$STAMP.json"
