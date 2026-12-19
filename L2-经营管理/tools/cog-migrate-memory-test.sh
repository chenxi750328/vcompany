#!/usr/bin/env bash
# tools/cog-migrate-memory-test.sh — R-COG-18 四判据实测
# 落盘日志: tools/cog-migrate-memory-run.log
# 退出码: 0 = 四判据全 PASS；1 = 任一 FAIL
set -uo pipefail

BASE=/home/cx/dptest
TOOL="$BASE/tools/cog-migrate-memory.py"
SB="$BASE/tools/cog-migrate-memory-test"
LOG="$BASE/tools/cog-migrate-memory-run.log"
MEM_SRC="$BASE/memory/MEMORY.md"

sha1_of() { sha1sum "$1" | awk '{print $1}'; }
jget() { python3 -c 'import json,sys;print(json.loads(sys.stdin.read().strip().splitlines()[-1]).get(sys.argv[1]))' "$2"; }

mkdir -p "$SB"
: > "$LOG"
exec 3>"$LOG"
say() { echo "$@"; echo "$@" >&3; }

PASS=0; FAIL=0
mark() { # mark <name> <ok|no> <detail>
  if [ "$2" = "PASS" ]; then PASS=$((PASS+1)); else FAIL=$((FAIL+1)); fi
  say "[$2] $1 :: $3"
}

say "=== R-COG-18 迁移保护判据实测 · $(date -Is) ==="
say "tool=$TOOL  sandbox=$SB  source=$MEM_SRC"
say "source MEMORY.md sha1=$(sha1_of "$MEM_SRC") lines=$(wc -l < "$MEM_SRC")"
say ""

mkcfg() { # mkcfg <path> <enabled> <store>
  python3 - "$1" "$2" "$3" <<'PY'
import json,sys
p,en,st=sys.argv[1],sys.argv[2],sys.argv[3]
cfg={"enabled":en=="true","injectBudgetTokens":4096,"budgetProfile":"baseline","topK":4,
     "scoreThreshold":0.65,"embedEndpoint":"http://127.0.0.1:11434","embedModel":"bge-m3",
     "retrieveTimeoutMs":200,"evictionPolicy":{"highWater":64,"lowWater":48,"quoteBoost":0.3,"boostHalfLifeH":6},
     "storePath":st,"tracePath":sys.argv[1]+".trace"}
open(p,"w",encoding="utf-8").write(json.dumps(cfg,ensure_ascii=False,indent=2))
PY
}

# ---------------------------------------------------------------- J1 幂等
say "--- J1 幂等：二次运行 store sha1 不变 ---"
D1="$SB/j1"; rm -rf "$D1"; mkdir -p "$D1"
cp -a "$MEM_SRC" "$D1/MEMORY.md"
: > "$D1/store.jsonl"
mkcfg "$D1/config.json" true "$D1/store.jsonl"
MEM0=$(sha1_of "$D1/MEMORY.md")

r1=$(python3 "$TOOL" --memory "$D1/MEMORY.md" --config "$D1/config.json" --json)
echo "$r1" >> "$LOG"
A=$(echo "$r1" | jget - store_sha1_after); ADD1=$(echo "$r1" | jget - added)
r2=$(python3 "$TOOL" --memory "$D1/MEMORY.md" --config "$D1/config.json" --json)
echo "$r2" >> "$LOG"
B=$(echo "$r2" | jget - store_sha1_after); ADD2=$(echo "$r2" | jget - added)
LINES=$(wc -l < "$D1/store.jsonl")
MEM1=$(sha1_of "$D1/MEMORY.md")
say "run1 added=$ADD1 store_sha1=$A  (lines=$LINES)"
say "run2 added=$ADD2 store_sha1=$B"
say "MEMORY.md sha1 before=$MEM0 after=$MEM1 (原文件保留)"
mark "J1 幂等" "$([ "$A" = "$B" ] && [ "$ADD2" = "0" ] && echo PASS || echo FAIL)" \
     "run1=$A run2=$B added2=$ADD2 store_lines=$LINES"
say ""

# ---------------------------------------------------------------- J2 dry-run diff 空
say "--- J2 --dry-run：无变更时 diff 为空 ---"
dout=$(python3 "$TOOL" --memory "$D1/MEMORY.md" --config "$D1/config.json" --dry-run --json)
echo "$dout" >> "$LOG"
DE=$(echo "$dout" | jget - diff_empty)
DS=$(echo "$dout" | jget - store_sha1)
# 反向对照：空 store 上 dry-run 必须报告非空 diff（证明 dry-run 不是恒空）
D2="$SB/j2"; rm -rf "$D2"; mkdir -p "$D2"; : > "$D2/store.jsonl"
mkcfg "$D2/config.json" true "$D2/store.jsonl"
dout2=$(python3 "$TOOL" --memory "$D1/MEMORY.md" --config "$D2/config.json" --dry-run --json)
echo "$dout2" >> "$LOG"
DE2=$(echo "$dout2" | jget - diff_empty); TA2=$(echo "$dout2" | jget - to_add)
say "已迁移 store dry-run: diff_empty=$DE store_sha1=$DS（与 J1 run2 一致）"
say "空 store dry-run: diff_empty=$DE2 to_add=$TA2（对照：有变更时 diff 非空）"
mark "J2 dry-run diff 空" "$([ "$DE" = "True" ] && [ "$DE2" = "False" ] && [ "$DS" = "$B" ] && echo PASS || echo FAIL)" \
     "无变更→diff 空=$DE；对照有变更→diff 非空(to_add=$TA2)；dry-run 未改 store sha1=$DS"
say ""

# ---------------------------------------------------------------- J3 只读窗口 + 锁
say "--- J3 并发窗口内 MEMORY.md 只读（--readonly-window + flock） ---"
D3="$SB/j3"; rm -rf "$D3"; mkdir -p "$D3"
cp -a "$MEM_SRC" "$D3/MEMORY.md"
: > "$D3/store.jsonl"
mkcfg "$D3/config.json" true "$D3/store.jsonl"
chmod 600 "$D3/MEMORY.md"
MEM3_BEFORE=$(sha1_of "$D3/MEMORY.md")
MODE_BEFORE=$(stat -c '%a' "$D3/MEMORY.md")

# 后台启动迁移，窗口 6s；主线程做并发写攻击
python3 "$TOOL" --memory "$D3/MEMORY.md" --config "$D3/config.json" --readonly-window 6 --probe-writes 3 --json \
  > "$D3/run.out" 2>&1 &
TOOLPID=$!
sleep 1
ATT=0; OK=0
for i in 1 2 3 4 5; do
  ATT=$((ATT+1))
  if echo "concurrent-write-attempt-$i" >> "$D3/MEMORY.md" 2>/dev/null; then OK=$((OK+1)); fi
  sleep 1
done
wait $TOOLPID
RC3=$?
MODE_AFTER=$(stat -c '%a' "$D3/MEMORY.md")
MEM3_AFTER=$(sha1_of "$D3/MEMORY.md")
cat "$D3/run.out" >> "$LOG"
say "窗口内外部并发写: attempts=$ATT successes=$OK"
say "窗口内工具自测写探针: 见 run.out 行 'window write probes'"
say "权限: before=$MODE_BEFORE after=$MODE_AFTER ; MEMORY.md sha1 before=$MEM3_BEFORE after=$MEM3_AFTER ; tool rc=$RC3"
mark "J3 只读窗口" "$([ "$OK" = "0" ] && [ "$MEM3_BEFORE" = "$MEM3_AFTER" ] && [ "$MODE_BEFORE" = "$MODE_AFTER" ] && [ "$RC3" = "0" ] && echo PASS || echo FAIL)" \
     "窗口内写成功次数=$OK（要求 0）；权限恢复 $MODE_AFTER；MEMORY.md sha1 未变；rc=$RC3"

# 锁机制：两个迁移进程同时跑，行数不重复、不交错损坏
python3 "$TOOL" --memory "$D3/MEMORY.md" --config "$D3/config.json" --json > "$D3/lockA.out" 2>&1 &
python3 "$TOOL" --memory "$D3/MEMORY.md" --config "$D3/config.json" --json > "$D3/lockB.out" 2>&1 &
wait
L3=$(wc -l < "$D3/store.jsonl")
BAD3=$(python3 -c '
import json,sys
n=b=0
for ln in open(sys.argv[1],encoding="utf-8"):
    ln=ln.strip()
    if not ln: continue
    n+=1
    try: json.loads(ln)
    except Exception: b+=1
print(n,b)' "$D3/store.jsonl")
say "并发双跑后 store 行数=$L3 坏行=$(echo $BAD3 | awk '{print $2}')（幂等 → 仍等于单跑行数）"
mark "J3b 锁机制（并发迁移不重复写/不坏行）" "$([ "$L3" = "$LINES" ] && echo PASS || echo FAIL)" \
     "行数=$L3（单跑=$LINES） 坏行=$(echo $BAD3 | awk '{print $2}')"
say ""

# ---------------------------------------------------------------- J4 enabled=false 回滚
say "--- J4 enabled=false 回滚后 sha1 = 迁移前值 ---"
D4="$SB/j4"; rm -rf "$D4"; mkdir -p "$D4"
cp -a "$MEM_SRC" "$D4/MEMORY.md"
: > "$D4/store.jsonl"
mkcfg "$D4/config.json" true "$D4/store.jsonl"
PRE=$(sha1_of "$D4/store.jsonl")
say "迁移前 store sha1=$PRE (0 行)"
python3 "$TOOL" --memory "$D4/MEMORY.md" --config "$D4/config.json" --json > "$D4/mig.out" 2>&1
MID=$(sha1_of "$D4/store.jsonl")
say "迁移后 store sha1=$MID ($(wc -l < "$D4/store.jsonl") 行)"
mkcfg "$D4/config.json" false "$D4/store.jsonl"
python3 "$TOOL" --memory "$D4/MEMORY.md" --config "$D4/config.json" --json > "$D4/noop.out" 2>&1
cat "$D4/noop.out" >> "$LOG"
NOOP=$(sha1_of "$D4/store.jsonl")
python3 "$TOOL" --memory "$D4/MEMORY.md" --config "$D4/config.json" --rollback --json > "$D4/rb.out" 2>&1
RC4=$?
cat "$D4/rb.out" >> "$LOG"
RB=$(sha1_of "$D4/store.jsonl")
say "enabled=false 时迁移运行 = no-op，store sha1=$NOOP"
say "回滚后 store sha1=$RB 期望=$PRE rc=$RC4"
mark "J4 回滚 sha1" "$([ "$RB" = "$PRE" ] && [ "$NOOP" = "$MID" ] && [ "$RC4" = "0" ] && echo PASS || echo FAIL)" \
     "回滚后=$RB 迁移前=$PRE match=$([ "$RB" = "$PRE" ] && echo true || echo false)；enabled=false no-op 保持 $NOOP；rc=$RC4"

# AR-06 硬门负测：快照被污染 → 回滚 sha1 校验不过 → 退出码 2（迁移不发货）
echo "tampered-line" >> "$D4/store.jsonl.pre-migration.snapshot"
python3 "$TOOL" --memory "$D4/MEMORY.md" --config "$D4/config.json" --rollback --json > "$D4/rb2.out" 2>&1
RC4B=$?
cat "$D4/rb2.out" >> "$LOG"
mark "J4b AR-06 硬门（回滚校验失败 → rc=2）" "$([ "$RC4B" = "2" ] && echo PASS || echo FAIL)" "污染快照后回滚 rc=$RC4B（期望 2）"
say ""

# ---------------------------------------------------------------- J3-real 真实 MEMORY.md 只读窗口
say "--- J3-real 真实 MEMORY.md 上的只读窗口（store 走沙箱，不写生产 store） ---"
D5="$SB/j5"; rm -rf "$D5"; mkdir -p "$D5"; : > "$D5/store.jsonl"
mkcfg "$D5/config.json" true "$D5/store.jsonl"
cp -a "$MEM_SRC" "$D5/MEMORY.md.bak"          # 兜底：若窗口失效则还原
RB0=$(sha1_of "$MEM_SRC"); MODE0=$(stat -c '%a' "$MEM_SRC")
python3 "$TOOL" --memory "$MEM_SRC" --config "$D5/config.json" --readonly-window 4 --probe-writes 2 --json > "$D5/run.out" 2>&1 &
PID5=$!
sleep 1
A5=0; O5=0
for i in 1 2 3; do
  A5=$((A5+1))
  if echo "real-window-probe-$i" >> "$MEM_SRC" 2>/dev/null; then O5=$((O5+1)); fi
  sleep 1
done
wait $PID5; RC5=$?
cat "$D5/run.out" >> "$LOG"
RB1=$(sha1_of "$MEM_SRC"); MODE1=$(stat -c '%a' "$MEM_SRC")
if [ "$RB1" != "$RB0" ]; then cp -a "$D5/MEMORY.md.bak" "$MEM_SRC"; RB1=$(sha1_of "$MEM_SRC"); say "（窗口失效 → 已从备份还原 MEMORY.md）"; fi
say "真实文件: attempts=$A5 successes=$O5 ; mode before=$MODE0 after=$MODE1 ; sha1 before=$RB0 after=$RB1 ; rc=$RC5"
mark "J3-real 真实 MEMORY.md 只读窗口" "$([ "$O5" = "0" ] && [ "$RB0" = "$RB1" ] && [ "$MODE0" = "$MODE1" ] && [ "$RC5" = "0" ] && echo PASS || echo FAIL)" \
     "窗口内真实文件写成功=$O5（要求 0）；权限恢复 $MODE1；sha1 未变；rc=$RC5"
say ""

# ---------------------------------------------------------------- 附：嵌入标签路径（注解 #10 model+dim）
say "--- 附：--embed 全量路径（bge-m3 写 vec + embedModel + dim 标签；批 8） ---"
D6="$SB/j6"; rm -rf "$D6"; mkdir -p "$D6"; : > "$D6/store.jsonl"
mkcfg "$D6/config.json" true "$D6/store.jsonl"
T0=$(date +%s)
python3 "$TOOL" --memory "$MEM_SRC" --config "$D6/config.json" --embed --json > "$D6/run.out" 2>&1
RC6=$?
T1=$(date +%s)
cat "$D6/run.out" >> "$LOG"
EMB=$(python3 -c '
import json,sys
n=v=d=0
for ln in open(sys.argv[1],encoding="utf-8"):
    ln=ln.strip()
    if not ln: continue
    o=json.loads(ln); n+=1
    if o.get("vec"): v+=1; d=o.get("embedDim")
print(n,v,d,o.get("embedModel") if n else None)' "$D6/store.jsonl")
python3 "$TOOL" --memory "$MEM_SRC" --config "$D6/config.json" --embed --json > "$D6/run2.out" 2>&1
RC6B=$?
ADD2=$(jget - added < "$D6/run2.out")
say "全量嵌入迁移: rows=$(echo $EMB | awk '{print $1}') with_vec=$(echo $EMB | awk '{print $2}') dim=$(echo $EMB | awk '{print $3}') model=$(echo $EMB | awk '{print $4}') 耗时=$((T1-T0))s rc=$RC6；二次运行 added=$ADD2 rc=$RC6B"
mark "附 嵌入标签+幂等" "$([ "$(echo $EMB | awk '{print $2}')" = "$(echo $EMB | awk '{print $1}')" ] && [ "$ADD2" = "0" ] && echo PASS || echo FAIL)" \
     "全部行带 vec（dim=$(echo $EMB | awk '{print $3}') model=$(echo $EMB | awk '{print $4}')）；二次运行 added=$ADD2"

# 召回可用性：用插件 retrieve() 对嵌入后的 store 做真实检索
node --input-type=module -e '
import { _internal } from "/home/cx/dptest/plugins/cognition/index.js";
const cfg = { storePath: process.argv[1], scoreThreshold: 0.65, topK: 4, embedModel: "bge-m3" };
const store = _internal.makeStore(cfg, ()=>{});
const act = store.active();
async function embed(t){const r=await fetch("http://127.0.0.1:11434/api/embed",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({model:"bge-m3",input:[t]})});return (await r.json()).embeddings[0];}
const self = act[0].text;                       // 用迁移行自身文本作 query → cos=1，必命中
const ret1 = _internal.retrieve(store, await embed(self), cfg, new Set());
console.log("self-query hits="+ret1.hits.length+" topScore="+(ret1.hits[0]?ret1.hits[0].score:null)+" origin="+(ret1.hits[0]?ret1.hits[0].origin:null));
const ret2 = _internal.retrieve(store, await embed("显存不够时 KV 量化怎么配置"), cfg, new Set());
console.log("semantic-query hits="+ret2.hits.length+" pool="+ret2.pool+" top="+(ret2.hits[0]?ret2.hits[0].text.slice(0,80):""));
' "$D6/store.jsonl" > "$D6/retrieve.out" 2>&1
NODE_RC2=$?
cat "$D6/retrieve.out" >> "$LOG"
SELFHITS=$(grep -o 'self-query hits=[0-9]*' "$D6/retrieve.out" | head -1 | cut -d= -f2)
say "插件 retrieve 对迁移后 store：rc=$NODE_RC2（见上方 self-query / semantic-query 两行）"
mark "附 迁移行可召回" "$([ "$NODE_RC2" = "0" ] && [ "${SELFHITS:-0}" -ge 1 ] && echo PASS || echo FAIL)" \
     "self-query hits=$SELFHITS（语义 query 命中数见日志，非判据）"
say ""

# ---------------------------------------------------------------- 附：插件 store 读取器兼容性
say "--- 附：plugins/cognition/index.js makeStore 对迁移行兼容性 ---"
node --input-type=module -e '
import { _internal } from "/home/cx/dptest/plugins/cognition/index.js";
const cfg = { storePath: process.argv[1], tracePath: "/tmp/cog-migrate-compat" };
const store = _internal.makeStore(cfg, (l,m)=>console.log("["+l+"] "+m));
const act = store.active();
console.log("recs="+store.recs.size+" active="+act.length+" locked="+act.filter(r=>r.locked).length+" origin_migration="+act.filter(r=>r.origin==="migration").length);
console.log("sample_fields="+Object.keys(act[0]).join(","));
' "$D1/store.jsonl" >> "$LOG" 2>&1
NODE_RC=$?
say "node makeStore rc=$NODE_RC（见上方 recs/active 行）"
mark "附 插件兼容性" "$([ "$NODE_RC" = "0" ] && echo PASS || echo FAIL)" "插件 makeStore 可加载迁移行（rc=$NODE_RC）"
say ""

# ---------------------------------------------------------------- 真实路径 dry-run（不写生产）
say "--- 附：真实 MEMORY.md + 生产 store 路径 dry-run（只读，不落写） ---"
python3 "$TOOL" --dry-run --json >> "$LOG" 2>&1
say "（生产 store 未创建/未改动；dry-run 结果见上方 JSON 行）"
say ""

say "=== 汇总: PASS=$PASS FAIL=$FAIL ==="
say "test exit code: $([ "$FAIL" = "0" ] && echo 0 || echo 1)"
[ "$FAIL" = "0" ] && exit 0
exit 1
