#!/usr/bin/env bash
# TSK-DEL-0975 克隆可移植性测试（AC①②③）
#
# AC③：克隆（干净路径 ≠ 本机仓）P0 六文件 grep /home/cx/dptest 计数=0（20:28 收窄：白名单取消）
# AC②：克隆内 serve.py 起服 + /api/taskboard 返回模拟台账数据（LEDGER_ROOT 路由端到端）
# AC①：克隆内 bash tools/ci.sh（台账根=本机真台账）败项集与基线对照——零路径型败项
#
# fixture：sim 台账（$SIM/data/task-registry.jsonl 含 marker 行 + closed 行应被过滤）。
# TSK-DEL-0975 修复轮：serve.py 的 DATA 已路由 LEDGER_ROOT/reviews-site/data —— 快路径读
# $SIM/reviews-site/data/task-board.json（不存在）⇒ 走 registry 回退路径（被测路由）。
# 克隆内旧 task-board.json（软件树）已不被读，删除仅作保险。
#
# 用法：bash tools/_test-0975-clone.sh [BRANCH]   （默认 task/TSK-DEL-0975-path-split）
set -u
BRANCH="${1:-task/TSK-DEL-0975-path-split}"
WORK=/tmp/clone-0975
SIM="$WORK/sim-ledger"
REAL=/home/cx/dptest
LIT=/home/cx/dptest
P0="tools/task-sign.py tools/identity-gate.py tools/task-register.py tools/task-update.py tools/ci.sh reviews-site/serve.py"
FAILS=0

rm -rf "$WORK"; mkdir -p "$WORK"
echo "=== 0) clone 到干净路径（≠ $REAL）==="
git clone --quiet --branch "$BRANCH" "$REAL" "$WORK/repo" || { echo "clone FAIL"; exit 1; }
cd "$WORK/repo" || exit 1
echo "  clone 路径=$(pwd)  HEAD=$(git log --oneline -1 | head -c 60)"

echo "=== AC③ P0 六文件 grep '$LIT'（计数=0）==="
# 口径（CTO 2026-12-14 20:28 收窄 chat-20261214-202831-d173ef）：台账默认根回退到脚本所在检出，
# 不把绝对路径写回文件 ⇒ 白名单取消，六文件字面量计数全部=0。
tot=0
for f in $P0; do
  n=$(grep -c "$LIT" "$f" || true)
  echo "  $f: $n"
  tot=$((tot + n))
done
if [ "$tot" -eq 0 ]; then echo "  AC③ 判定: PASS（总计=0）"; else echo "  AC③ 判定: FAIL（总计=$tot）"; FAILS=$((FAILS+1)); fi
# 结构断言：task-sign 默认根=env→_CHECKOUT_ROOT 回退链，且无 _SW_ROOT 名字
if grep -qF 'ROOT = os.environ.get("TASK_SIGN_ROOT") or os.environ.get("VCOMPANY_LEDGER_ROOT") or _CHECKOUT_ROOT' tools/task-sign.py \
   && ! grep -q '_SW_ROOT' tools/task-sign.py; then
  echo "  task-sign 默认根回退链/变量名: OK"
else
  echo "  task-sign 默认根回退链/变量名: FAIL"; FAILS=$((FAILS+1))
fi

echo "=== fixture：sim 台账 ==="
mkdir -p "$SIM/data" "$SIM/reports"
cat > "$SIM/data/task-registry.jsonl" <<'EOF'
{"id":"TSK-MOCK-0975","category":"DEL","sub_type":"task","title":"0975 模拟台账 marker 任务","status":"open","owner_seat":"chenfangjin","created_ts":"2026-12-14T21:00:00+08:00","updated_ts":"2026-12-14T21:00:00+08:00","priority":"P1","acceptance_criteria":"sim marker","stage":"registration","process_template":"SIMPLE","dispatcher":"chenfangjin"}
{"id":"TSK-MOCK-0975-CLOSED","category":"DEL","title":"closed 行（看板应过滤）","status":"closed","owner_seat":"chenfangjin"}
EOF
rm -f reviews-site/data/task-board.json
echo "  sim=$SIM（marker=TSK-MOCK-0975；closed 行应被过滤）；已删克隆内旧 task-board.json 缓存（保险）"

echo "=== AC② serve.py 起服 + /api/taskboard ==="
PORT=$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')
VCOMPANY_LEDGER_ROOT="$SIM" PORT="$PORT" python3 reviews-site/serve.py >"$WORK/serve.log" 2>&1 &
SPID=$!
RESP=""
for i in $(seq 1 60); do
  sleep 0.5
  RESP=$(curl -s --max-time 3 "http://127.0.0.1:$PORT/api/taskboard" 2>/dev/null) && [ -n "$RESP" ] && break
done
printf '%s' "$RESP" > "$WORK/board-response.json"
printf '%s' "$RESP" | python3 -c '
import sys, json
try:
    d = json.loads(sys.stdin.read())
except Exception as e:
    print("  响应解析失败:", e); sys.exit(1)
ids = [t.get("id") for t in d.get("tasks", [])]
has = "TSK-MOCK-0975" in ids
closed_gone = "TSK-MOCK-0975-CLOSED" not in ids
print("  taskboard total=%s tasks=%d" % (d.get("total"), len(ids)))
print("  marker 在响应=%s；closed 已过滤=%s" % (has, closed_gone))
sys.exit(0 if (has and closed_gone) else 1)
'
AC2=$?
kill "$SPID" 2>/dev/null; wait "$SPID" 2>/dev/null
if [ "$AC2" -eq 0 ]; then echo "  AC② 判定: PASS"; else echo "  AC② 判定: FAIL（serve 日志: $WORK/serve.log 尾 5 行）"; tail -5 "$WORK/serve.log"; FAILS=$((FAILS+1)); fi

echo "=== AC① 克隆 ci.sh（台账根=本机真台账；败项集对照基线）==="
echo "  日志: $WORK/ci-real.log（约 5 分钟）"
VCOMPANY_LEDGER_ROOT="$REAL" bash tools/ci.sh > "$WORK/ci-real.log" 2>&1
CI_RC=$?
echo "  ci rc=$CI_RC"
grep -E '^  ❌' "$WORK/ci-real.log" | head -12
echo "  （判定口径：败项集中不得有路径型败项——FileNotFoundError/No such file 指向软件或台账路径；"
echo "   语义/数据败项与基线 /tmp/ci-0975-base.log、run2 /tmp/ci-0975-run2.log 对照）"

echo
echo "=== 汇总 ==="
echo "  AC③=$([ "$tot" -eq 0 ] && echo PASS || echo FAIL)  AC②=$([ "$AC2" -eq 0 ] && echo PASS || echo FAIL)  AC①=见上（rc=$CI_RC，需对照败项性质）"
exit "$FAILS"