#!/usr/bin/env bash
# ============================================================================
# COG TR2 ② host 插件接线 + 冒烟（plugins/cognition/ · 基线 D1-a/D2-a/D3-a）
# 场景矩阵（每场景独立 DSH_HOME 副本 = store/trace/sessions 全隔离）：
#   S0 接线    --dump-config 树末 = id:cognition → 仓内 index.js
#   S1 W1 写   事实句 → store put≥1 / trace write≥1 / 红线句 locked=true
#   S2 召回    新会话相关问 → trace recall+inject / 会话日志含注入块（A1-1 一致性）
#   S3 空命中  预置库 + 无关问 → skip reason=no_hit，无 inject
#   S4 A/B 对照 enabled=false → 零 trace、日志零注入块
#   S5 嵌入挂  死端口 → skip(embedding_unavailable)，步仍完成（exit 0）
#   S6 超时    350ms 延迟嵌入 → 200ms 硬顶 → skip(timeout)，步仍完成
#   S8 红线    插件文件 grep llm/stream|agent/request = 0（R-10 挂点唯一）
# 运行期 ¥0：本地 OLLAMA 11434 qwen3.8:27b-64k + nomic-embed-text
# ============================================================================
set -u
ROOT=/home/cx/dptest
D02=/home/cx/.local/dsh-02/node_modules/.bin/dsh
SMOKE=$ROOT/tools/cog-tr2/smoke
BASE=$SMOKE/home
TRACE_GLOB='logs/cognition/trace-*.jsonl'
PASS=0; FAIL=0
ok(){ echo "  PASS  $1"; PASS=$((PASS+1)); }
ko(){ echo "  FAIL  $1"; FAIL=$((FAIL+1)); }
check(){ if [ "$2" -eq 0 ]; then ok "$1"; else ko "$1"; fi; }

fresh(){
  local h=$SMOKE/home-$1
  rm -rf "$h"; cp -a "$BASE" "$h"
  rm -rf "$h/data" "$h/logs" "$h/sessions"
  echo "$h"
}
tlines(){ # home → 拼全 trace 行
  cat $1/$TRACE_GLOB 2>/dev/null
}
run_h(){ # home task → stdout=模型回答, rc=0 表示步完成
  local h=$1; shift
  DSH_HOME=$h COG_CONFIG=${COG_CONFIG:-} $D02 --profile cog "$@" 2>/dev/null
}
warm_embed(){ # 预热本地嵌入端点（保持 nomic 常驻 → 首调 <200ms）
  # 注：D3-a 的 200ms 超时门仍由 S6 慢端点（350ms）独立验证，预热不削弱任何断言
  # 双发预热：一次确保常驻，一次确认热路径（ollama 空闲卸载窗口 ~5min，2s 间隙偶发掉载 → 双发兜底）
  local i ok=0
  for i in 1 2 3; do
    if curl -s -m 8 -X POST http://127.0.0.1:11434/api/embed -H 'Content-Type: application/json' \
      -d '{"model":"nomic-embed-text","input":["cog-smoke warmup"]}' >/dev/null 2>&1; then
      sleep 1; ok=$((ok+1));
    fi
  done
  [ "$ok" -ge 2 ] && return 0 || return 0   # 预热尽力而为；S6 慢端点独立验证超时门
}

echo "### S0 接线（--dump-config）"
h0=$BASE
dump=$(DSH_HOME=$h0 $D02 --profile cog --dump-config 2>&1)
echo "$dump" | grep -qE '^\s*- id: cognition$' && check "config 树含 id:cognition" 0 || check "config 树含 id:cognition" 1
echo "$dump" | grep -q 'plugins/cognition' && check "指向仓内插件文件" 0 || check "指向仓内插件文件" 1
[ -L $h0/profiles/cog/plugins/cognition.js ] && check "符号链接→dptest 仓 index.js" 0 || check "符号链接→dptest 仓 index.js" 1

echo "### S1 W1 写路径（红线事实句）"
h1=$(fresh s1)
warm_embed
out1=$(run_h "$h1" "记住并复述这个事实（一两句话即可）：COG-SMOKE 本机嵌入服务必须运行在端口 11434，模型名为 nomic-embed-text。")
rc1=$?
sleep 2
store1=$h1/data/cognition.jsonl
puts=$(grep -c '"op":"put"' "$store1" 2>/dev/null || echo 0)
writes=$(tlines "$h1" | grep -c '"event":"write"' || true)
locked=$(grep -c '"locked":true' "$store1" 2>/dev/null || echo 0)
check "步完成 exit 0（回答：${out1:0:40}…）" $rc1
[ "$puts" -ge 1 ] && check "store put ≥1（实际 $puts）" 0 || check "store put ≥1（实际 $puts）" 1
[ "$writes" -ge 1 ] && check "trace write 事件 ≥1（实际 $writes）" 0 || check "trace write 事件 ≥1（实际 $writes）" 1
[ "$locked" -ge 1 ] && check "红线句 locked=true（实际 $locked）" 0 || check "红线句 locked=true（实际 $locked）" 1

echo "### S2 跨会话召回 + 注入（日志一致性）"
h2=$h1
warm_embed
out2=$(run_h "$h2" "COG-SMOKE 的嵌入服务跑在哪个端口？模型名是什么？（一两句话）")
rc2=$?
sleep 2
recalls=$(tlines "$h2" | grep -c '"event":"recall"' || true)
injs=$(tlines "$h2" | grep -c '"event":"inject"' || true)
logblock=0
if zstd -dc $(find "$h2" -name '*.jsonl.zstd' 2>/dev/null) 2>/dev/null | grep -q 'COG shared memory recall'; then logblock=0; else logblock=1; fi
check "新会话步完成 exit 0" $rc2
[ "$recalls" -ge 1 ] && check "trace recall ≥1" 0 || check "trace recall ≥1（0）" 1
[ "$injs" -ge 1 ] && check "trace inject ≥1" 0 || check "trace inject ≥1（0）" 1
check "会话日志含注入块（A1-1 一致性）" $logblock
if [ "$injs" -ge 1 ]; then
  # inject 事件五要素（C6）：injectedTokens/hits/score/eventId/sourceStep
  tline=$(tlines "$h2" | grep '"event":"inject"' | tail -1)
  for k in injectedTokens hits score eventId sourceStep; do
    echo "$tline" | grep -q "\"$k\"" && check "inject 事件含 $k" 0 || check "inject 事件含 $k" 1
  done
fi

echo "### S3 无关问 → no_hit（预置非空库）"
h3=$(fresh s3)
[ -f "$h1/data/cognition.jsonl" ] && cp "$h1/data/cognition.jsonl" "$h3/data/cognition.jsonl" 2>/dev/null || { mkdir -p "$h3/data"; }
warm_embed
out3=$(run_h "$h3" "乒乓球发球时球先触网再越过球网落在对方台区，怎么判罚？（一句话）")
rc3=$?
sleep 2
nohits=$(tlines "$h3" | grep '"event":"skip"' | grep -c '"reason":"no_hit"' || true)
injs3=$(tlines "$h3" | grep -c '"event":"inject"' || true)
check "步完成 exit 0" $rc3
[ "$nohits" -ge 1 ] && check "skip(no_hit) ≥1" 0 || check "skip(no_hit) ≥1（0）" 1
[ "$injs3" -eq 0 ] && check "无 inject（零污染）" 0 || check "无 inject（意外 $injs3）" 1

echo "### S4 A/B 对照（enabled=false 静默 no-op）"
cat > $SMOKE/config-off.json <<'EOF'
{
  "enabled": false,
  "injectBudgetTokens": 4096,
  "budgetProfile": "baseline",
  "topK": 8,
  "scoreThreshold": 0.7,
  "embedEndpoint": "http://127.0.0.1:11434",
  "embedModel": "nomic-embed-text",
  "retrieveTimeoutMs": 200,
  "evictionPolicy": { "highWater": 64, "lowWater": 48, "quoteBoost": 0.3, "boostHalfLifeH": 6 },
  "storePath": "$DSH_HOME/data/cognition.jsonl",
  "tracePath": "$DSH_HOME/logs/cognition"
}
EOF
h4=$(fresh s4)
cp "$h1/data/cognition.jsonl" "$h4/data/cognition.jsonl" 2>/dev/null || mkdir -p "$h4/data"
out4=$(COG_CONFIG=$SMOKE/config-off.json DSH_HOME=$h4 $D02 --profile cog "COG-SMOKE 的嵌入服务跑在哪个端口？（一句话）" 2>/dev/null)
rc4=$?
sleep 2
tl4=$(tlines "$h4" | wc -l)
lb4=0
if zstd -dc $(find "$h4" -name '*.jsonl.zstd' 2>/dev/null) 2>/dev/null | grep -q 'COG shared memory recall'; then lb4=1; else lb4=0; fi
check "步完成 exit 0" $rc4
[ "$tl4" -eq 0 ] && check "零 trace 事件（实际 $tl4）" 0 || check "零 trace 事件（实际 $tl4）" 1
check "日志零注入块" $lb4

echo "### S5 嵌入服务挂 → skip(embedding_unavailable)，宿主不阻断"
sed 's|http://127.0.0.1:11434|http://127.0.0.1:11999|' $SMOKE/config-off.json | sed 's/"enabled": false/"enabled": true/' > $SMOKE/config-dead.json
h5=$(fresh s5)
out5=$(COG_CONFIG=$SMOKE/config-dead.json DSH_HOME=$h5 $D02 --profile cog "记一下：COG-SMOKE 冒烟 S5 场景编号是 11999，这是一条待沉淀事实。（一句话确认）" 2>/dev/null)
rc5=$?
sleep 2
sk5=$(tlines "$h5" | grep '"event":"skip"' | grep -c '"reason":"embedding_unavailable"' || true)
check "宿主步完成（嵌入挂仍出回答）" $rc5
[ "$sk5" -ge 1 ] && check "skip(embedding_unavailable) ≥1" 0 || check "skip(embedding_unavailable) ≥1（0）" 1
[ -n "$out5" ] && check "模型回答非空：${out5:0:30}…" 0 || check "模型回答非空" 1

echo "### S6 嵌入延迟>200ms → skip(timeout)"
h6=$(fresh s6)
# 黑盒延迟服务端（350ms 才回）
cat > $SMOKE/blackhole11888.js <<'EOF'
const http = require('http');
http.createServer((req, res) => {
  req.resume();
  setTimeout(() => {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ embeddings: [[0.01, 0.02]] }));
  }, 350);
}).listen(11888, '127.0.0.1', () => console.log('bh-ok'));
EOF
node $SMOKE/blackhole11888.js > /dev/null 2>&1 &
BH=$!
sleep 0.6
sed 's|http://127.0.0.1:11434|http://127.0.0.1:11888|; s/"enabled": false/"enabled": true/' $SMOKE/config-off.json > $SMOKE/config-slow.json
out6=$(COG_CONFIG=$SMOKE/config-slow.json DSH_HOME=$h6 $D02 --profile cog "记一下：COG-SMOKE 冒烟 S6 场景编号是 11888。（一句话确认）" 2>/dev/null)
rc6=$?
kill $BH 2>/dev/null
sleep 2
sk6=$(tlines "$h6" | grep '"event":"skip"' | grep -c '"reason":"timeout"' || true)
check "宿主步完成（200ms 顶仍出回答）" $rc6
[ "$sk6" -ge 1 ] && check "skip(timeout) ≥1" 0 || check "skip(timeout) ≥1（0）" 1

echo "### S8 红线挂点（R-10：plugin 只挂 pre-step 瀑布）"
grep -qnE 'llm/stream|agent/request' $ROOT/plugins/cognition/index.js
rc8=$?
[ $rc8 -ne 0 ] && check "红线词汇 grep = 0 命中" 0 || check "红线词汇 grep = 0 命中" 1
grep -qE "ctx\.on\('agent/pre-step'" $ROOT/plugins/cognition/index.js && check "挂点 = agent/pre-step" 0 || check "挂点 = agent/pre-step" 1

echo
echo "================ 冒烟结果 ================"
echo "PASS=$PASS FAIL=$FAIL"
[ $FAIL -eq 0 ] && echo "SMOKE ALL GREEN" || echo "SMOKE HAS FAILURES"
exit $FAIL
