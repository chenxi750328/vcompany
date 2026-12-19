#!/usr/bin/env bash
# recompute-bottleneck.sh —— WO-REV-瓶颈归因复算（评审批注 #15）
# 用途：任何人可在同一机器上复算「显存/嵌入模型归因」与「当前瓶颈定案」。
# 纪律：每个数字 = 值 + 来源命令 + 时间戳。本脚本只读，不改动任何服务。
# 注意：本脚本【不】加载 27B 到显存（Strata 正在服务生产会话，互斥是算术必然，见 §3）。
set -uo pipefail

TS() { date '+%Y-%m-%d %H:%M:%S %Z'; }
OLLAMA=http://127.0.0.1:11434
STRATA=http://127.0.0.1:8080
NVIDIA=/usr/lib/wsl/lib/nvidia-smi   # WSL 下 nvidia-smi 不在 PATH

echo "=== 0. 采样时间 ==="; TS

echo
echo "=== 1. GPU 总量 / 已用 / 空闲（Strata 服务中的稳态） ==="
for i in 1 2 3 4 5; do
  $NVIDIA --query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu --format=csv,noheader
  sleep 3
done

echo
echo "=== 2. 嵌入模型显存占用复算（nomic 0.32GB 说法的来源） ==="
echo "-- 磁盘体积（/api/tags 的 size 字段） --"
curl -s -m 10 $OLLAMA/api/tags | python3 -c "
import sys,json
for m in json.load(sys.stdin)['models']:
    if 'embed' in m['name'] or m['name'].startswith('bge'):
        b=m['size']; print(f\"{m['name']}: {b} B = {b/1048576:.1f} MiB = {b/1e9:.3f} GB\")
"
echo "-- 常驻显存（/api/ps 的 size_vram） --"
for mdl in nomic-embed-text bge-m3; do
  curl -s -m 60 $OLLAMA/api/embed -H 'Content-Type: application/json' -d "{\"model\":\"$mdl\",\"input\":\"probe\"}" >/dev/null
  curl -s -m 10 $OLLAMA/api/ps | python3 -c "
import sys,json
for m in json.load(sys.stdin).get('models') or []:
    v=m.get('size_vram') or 0
    print(f\"{m['name']}: size_vram={v} B = {v/1048576:.1f} MiB = {v/1e9:.3f} GB\")
"
  echo "   GPU 快照（加载后）: $($NVIDIA --query-gpu=memory.used,memory.free --format=csv,noheader,nounits) MiB"
  curl -s -m 30 $OLLAMA/api/generate -H 'Content-Type: application/json' -d "{\"model\":\"$mdl\",\"prompt\":\"x\",\"keep_alive\":0}" >/dev/null
  sleep 3
  echo "   GPU 快照（卸载后）: $($NVIDIA --query-gpu=memory.used,memory.free --format=csv,noheader,nounits) MiB"
done

echo
echo "=== 3. 互斥算术复算（Strata 常驻 vs 27B 需求） ==="
python3 - <<'EOF'
import json, urllib.request
def gpu():
    import subprocess
    out = subprocess.run(["/usr/lib/wsl/lib/nvidia-smi","--query-gpu=memory.total,memory.used,memory.free","--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout.strip().split(",")
    return int(out[0]), int(out[1]), int(out[2])
total, used, free = gpu()
man = json.load(open("/home/cx/.ollama/models/manifests/registry.ollama.ai/library/qwen3.8/27b-96k"))
weights = sum(l["size"] for l in man["layers"])
w_mib = weights/1048576
print(f"GPU total={total} MiB  used={used} MiB  free={free} MiB")
print(f"qwen3.8:27b-96k 权重 = {weights} B = {w_mib:.1f} MiB = {weights/1e9:.2f} GB")
print(f"27B 上卡所需 > free ?  {w_mib:.1f} > {free}  => {w_mib > free}")
print(f"Strata 常驻 + 27B 权重 = {used + w_mib:.1f} MiB  vs total {total} MiB  => 溢出 {used + w_mib - total:.1f} MiB")
print(f"nomic 占整卡比例 = {323150151/1048576:.1f} MiB / {total} MiB = {323150151/1048576/total*100:.2f}%")
print(f"若 27B@96k 需 18.57 GB（原批注值），余量 = {total - 18570} MiB，远大于 nomic 的 308 MiB => 容量上不可能挤出")
EOF

echo
echo "=== 4. 变体切换（换载真实来源）复算 ==="
echo "-- journal 覆盖窗口（起点=最早一条 ollama 记录） --"
journalctl -u ollama -q 2>/dev/null | head -1 | cut -c1-24
journalctl -u ollama -q 2>/dev/null | tail -1 | cut -c1-24
echo "-- 各上下文档位 worker 启动次数（全 journal） --"
journalctl -u ollama -q 2>/dev/null | grep 'starting llama-server' | grep -oE '\-c [0-9]+' | sort | uniq -c | sort -rn
echo "-- 27B 相关加载行（近 7 天） --"
journalctl -u ollama -q --since "7 days ago" 2>/dev/null | grep -cE 'qwen3\.8:27b'
echo "-- cudaMalloc failed 次数（全 journal） --"
journalctl -u ollama -q 2>/dev/null | grep -c 'cudaMalloc failed'

echo
echo "=== 5. 互斥强制器实际动作（嵌入模型能否常驻） ==="
tail -6 /home/cx/dptest/reports/gpu-mutex-events.jsonl

echo
echo "=== 6. 嵌入调用延迟复算（冷 vs 热） ==="
t0=$(date +%s%N); curl -s -m 60 $OLLAMA/api/embed -H 'Content-Type: application/json' -d '{"model":"nomic-embed-text","input":"cold probe"}' >/dev/null; t1=$(date +%s%N)
echo "cold embed = $(( (t1-t0)/1000000 )) ms"
t0=$(date +%s%N); curl -s -m 60 $OLLAMA/api/embed -H 'Content-Type: application/json' -d '{"model":"nomic-embed-text","input":"warm probe"}' >/dev/null; t1=$(date +%s%N)
echo "warm embed = $(( (t1-t0)/1000000 )) ms"

echo
echo "=== 7. 当前瓶颈：单步成本（Strata /metrics 实时窗口） ==="
curl -s -m 8 $STRATA/metrics | python3 -c "
import sys,json,statistics
d=json.load(sys.stdin); e=d['engine']; reqs=d.get('requests') or []
print('engine:', {k:e.get(k) for k in ['model','max_context','kv','kv_resident','expert_slots','expert_cache_mib','vram_free_mib','arena_mib','conversation_cache_mib']})
pt=[r['prompt_tokens'] for r in reqs]; pm=[r['prompt_ms'] for r in reqs]; dm=[r['decode_ms'] for r in reqs if r.get('decode_ms')]
ot=[r['output_tokens'] for r in reqs]; pr=[r['prompt_read'] for r in reqs if r.get('prompt_read')]
dur=[r['duration_s'] for r in reqs]
print(f'n={len(reqs)}')
print(f'prompt_tokens p50={statistics.median(pt)}  prompt_read p50={statistics.median(pr)}  reused p50={statistics.median([r.get(\"reused\",0) for r in reqs])}')
print(f'prefill_ms p50={statistics.median(pm)}  decode_ms p50={statistics.median(dm)}  output p50={statistics.median(ot)}  step_wall_s p50={statistics.median(dur)}')
cold=[pm[i]/pr[i]*1000 for i in range(len(reqs)) if pr[i] and pm[i]]
print(f'冷 prefill 单价 = {statistics.median(cold):.3f} ms / 1000 read token  => 每 10K token ≈ {statistics.median(cold)*10:.1f} s')
dec=[ot[i]*1000/dm[i] for i in range(len(reqs)) if dm[i] and ot[i]]
print(f'decode tok/s p50 = {statistics.median(dec):.1f}')
"

echo
echo "=== 8. 单步成本（Strata 引擎日志，近 3 小时，逐请求解析） ==="
python3 - <<'EOF'
import re, statistics, datetime
LOG="/home/cx/src/Strata/strata-q2_0.log"
pat=re.compile(r"prompt (\d+) tokens = (\d+) reused \+ (\d+)(?: of (\d+))? read in (\d+) ms.*?(\d+) generated in (\d+) ms")
rows=[]
for line in open(LOG, encoding="utf-8", errors="ignore"):
    m=pat.search(line)
    if m:
        pt,reu,read,readtot,pms,gen,dms=map(int,m.groups())
        rows.append((pt,reu,read,pms,gen,dms,(pms+dms)/1000))
print("n_requests_parsed =", len(rows))
if rows:
    pt=[r[0] for r in rows]; read=[r[2] for r in rows]; pms=[r[3] for r in rows]
    gen=[r[4] for r in rows]; dms=[r[5] for r in rows]; wall=[r[6] for r in rows]
    def p50(x): return round(statistics.median(x),1)
    def p90(x): return round(statistics.quantiles(x, n=10)[8],1)
    print(f"prompt tokens  p50={p50(pt)} p90={p90(pt)} max={max(pt)}")
    print(f"read tokens    p50={p50(read)} p90={p90(read)} max={max(read)}")
    print(f"prefill ms     p50={p50(pms)} p90={p90(pms)} max={max(pms)}")
    print(f"output tokens  p50={p50(gen)} p90={p90(gen)} max={max(gen)}")
    print(f"decode ms      p50={p50(dms)} p90={p90(dms)} max={max(dms)}")
    print(f"step wall s    p50={p50(wall)} p90={p90(wall)} max={max(wall)}")
    cold=[pms[i]/read[i]*1000 for i in range(len(rows)) if read[i]>2000 and pms[i]]
    if cold: print(f"冷 prefill 单价 = {statistics.median(cold):.3f} ms/1000 read token")
    tot=sum(pms)/1000
    print(f"窗口内 prefill 总耗时 = {tot:.1f} s；decode 总耗时 = {sum(dms)/1000:.1f} s")
EOF

echo
echo "=== 9. thresholdRatio 现状复算（0.8 是否仍是生效值） ==="
grep -rh 'thresholdRatio' /home/cx/.dsh-02/profiles/web/node_modules/@vcompany/*/cordis.patch.yml 2>/dev/null | sort | uniq -c
python3 - <<'EOF'
CW=262144; MAXT=16384; HEAD=4096
for ratio in (0.8, 0.6):
    th=min(ratio*CW, (CW-MAXT)-HEAD)
    print(f"ratio {ratio} -> threshold = {int(th)} tokens")
d=int(0.8*CW)-int(min(0.6*CW,(CW-MAXT)-HEAD))
print(f"0.8 与 0.6 阈值差 = {d} tokens")
print(f"按 6.9 s/10K token 冷 prefill 单价，每步节省 ≈ {d/10000*6.9:.1f} s")
EOF

echo
echo "=== 10. 门禁现状（闭环统计） ==="
python3 /home/cx/smartag/scripts/closure-stats.py
echo "-- 本工作项在 registry 中的状态 --"
grep -o '"wo_id": "WO-REV-瓶颈归因复算"[^}]*' /home/cx/smartag/data/wo-registry.jsonl | head -1
