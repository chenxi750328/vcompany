#!/bin/bash
# 配对 A/B：同一窗口内先测"生产配置副本"（A），再测变体（B），最后出 delta 表。
# 消除机器状态漂移（今晚方差大：同配置 decode p50 在 48–85 之间波动）。
# 用法: [IDLE_NEED=300] bash tools/strata-ab-pair.sh <变体名> [变体参数...]
set -u
AB=/home/cx/dptest/tools/strata-ab.sh
OUT=/mnt/h/runbook/strata-ab
V=${1:?用法: strata-ab-pair.sh <变体名> [参数...]}; shift
TAG=$(date +%m%d-%H%M)
A="$OUT/pairA-$V-$TAG"; B="$OUT/pairB-$V-$TAG"

echo "=== 配对 A/B：$V  ($(date '+%F %T')) ==="
echo "--- A 臂（生产配置副本）---"
unless=${UNLESS:-}; IDLE_NEED=${IDLE_NEED:-300} bash "$AB" "$(basename "$A")" ${UNLESS:+$UNLESS} 2>&1 | tail -3
echo "--- B 臂（变体：$*）---"
IDLE_NEED=${IDLE_NEED:-300} bash "$AB" "$(basename "$B")" "$@" 2>&1 | tail -3

python3 - "$OUT/$(basename "$A")" "$OUT/$(basename "$B")" "$V" <<'PY' 2>&1 | tee "$OUT/PAIR-$V-$TAG.txt"
import json, pathlib, sys
a=pathlib.Path(sys.argv[1]); b=pathlib.Path(sys.argv[2]); v=sys.argv[3]
def load(p):
    for f in (p.with_suffix('.engine.log'), p.with_suffix('.server.log')):
        if f.exists() and f.stat().st_size:
            return f
    return None
import subprocess
def metrics(logf):
    """用取证解析器取四指标（命中率/接受率/decode 等）。"""
    out=subprocess.run(['python3','/home/cx/dptest/tools/strata-perf-forensics.py','--log',str(logf),
                        '--tail','4000','--json','/tmp/_pair.json'],capture_output=True)
    try: return json.load(open('/tmp/_pair.json'))
    except Exception: return {}
la, lb = load(a), load(b)
if not (la and lb):
    print("  ⚠️ 缺少某一臂的引擎日志，无法比对"); raise SystemExit(1)
ma, mb = metrics(la), metrics(lb)
def g(d,*ks):
    for k in ks:
        d=d.get(k) if isinstance(d,dict) else None
        if d is None: return None
    return d
rows=[
 ("decode 生成 p50 (tok/s)", g(ma,'decode','generated_tok_s_p50'), g(mb,'decode','generated_tok_s_p50')),
 ("done 端到端 p50 (tok/s)", g(ma,'decode','done_tok_s_p50'), g(mb,'decode','done_tok_s_p50')),
 ("专家命中率 p50 (%)", g(ma,'experts','hit_pct_p50'), g(mb,'experts','hit_pct_p50')),
 ("真 prefill p50 (tok/s)", g(ma,'prefill_real','tok_per_s','p50'), g(mb,'prefill_real','tok_per_s','p50')),
 ("KV pinned (GiB)", g(ma,'kv_stream','pinned_gib'), g(mb,'kv_stream','pinned_gib')),
 ("KV RAM 读 p50 (MiB)", g(ma,'kv_stream','ram_read_mib_p50'), g(mb,'kv_stream','ram_read_mib_p50')),
 ("park p50 (ms)", g(ma,'conversation_cache','park_ms_p50'), g(mb,'conversation_cache','restore_ms_p50')),
 ("restore p50 (ms)", g(ma,'conversation_cache','restore_ms_p50'), g(mb,'conversation_cache','restore_ms_p50')),
 ("驻留 (GiB)", g(ma,'experts','resident_gib_last'), g(mb,'experts','resident_gib_last')),
 ("blob 读", g(ma,'experts','blob_reads_last'), g(mb,'experts','blob_reads_last')),
]
print(f"\n=== 配对 A/B 结果：{v}（A=生产配置副本，B=变体，同一窗口）===")
print(f"  {'指标':<26}{'A 基线':>12}{'B 变体':>12}{'Δ':>12}")
for name, x, y in rows:
    if x is None or y is None:
        print(f"  {name:<26}{str(x):>12}{str(y):>12}{'—':>12}"); continue
    d = y - x
    pct = f"{100*d/x:+.1f}%" if x else "—"
    print(f"  {name:<26}{x:>12.2f}{y:>12.2f}{d:>+8.2f} {pct}")
PY
echo "  配对报告: $OUT/PAIR-$V-$TAG.txt"
