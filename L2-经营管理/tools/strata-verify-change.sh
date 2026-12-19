#!/bin/bash
# 变更后自动验收：重启 Strata → 采集 → 与记录基线逐项比对 → 出 PASS/FAIL
# 用法: [IDLE_NEED=300] bash tools/strata-verify-change.sh [基线JSON]
# 基线默认 /mnt/h/runbook/strata-ab/baseline-forensics-v2.json
set -u
BASE=${1:-/mnt/h/runbook/strata-ab/baseline-forensics-v2.json}   # v2 含 decode 字段
OUT=/mnt/h/runbook/strata-ab
TS=$(date +%m%d-%H%M); VER=$OUT/verify-$TS.txt
LOG=$(python3 -c "import json;print(json.load(open('/home/cx/src/Strata/strata-q2_0.json'))['log'])" 2>/dev/null)
[ -n "${LOG:-}" ] || LOG=/home/cx/src/Strata/strata-q2_0.log
NEED=${IDLE_NEED:-60}

if [ "${FORCE:-0}" != "1" ]; then
  for i in $(seq 1 40); do
    q=$(( $(date +%s) - $(stat -c %Y "$LOG") ))
    s=$(curl -s -m 4 http://127.0.0.1:8080/v1/status 2>/dev/null | python3 -c "import sys,json;print((json.load(sys.stdin).get('concurrency') or {}).get('serving',0))" 2>/dev/null || echo 0)
    [ "$q" -ge "$NEED" ] && [ "${s:-0}" = "0" ] && break
    echo "  等待空闲（静默 ${q}s/${NEED}s, serving=$s）"; sleep 15
  done
fi

echo "=== 变更验收 $TS ===" | tee "$VER"
echo "  记录变更前配置: $(python3 -c "import json;print(' '.join(json.load(open('/home/cx/src/Strata/strata-q2_0.json'))['args'][-8:]))" 2>/dev/null)" | tee -a "$VER"
MARK=$(wc -l < "$LOG")
echo "  日志标记行 $MARK；重启 Strata …" | tee -a "$VER"
sudo systemctl restart strata || { echo "  ⚠️ 重启失败"; exit 2; }
for i in $(seq 1 60); do curl -sf -m 3 http://127.0.0.1:8080/v1/models >/dev/null 2>&1 && break; sleep 3; done
echo "  就绪（等了约 $((i*3))s）" | tee -a "$VER"
sleep 10

echo "--- 启动判据（新日志尾部）---" | tee -a "$VER"
tail -n +$((MARK+1)) "$LOG" | grep -aoE "resident RAM: [0-9.]+ GiB of experts in RAM, [0-9]+ exchanged with the VRAM tier, [0-9]+ blob reads from the file|KV streaming: [0-9]+ of [0-9]+ cells per QSA layer in VRAM, the K/V in [0-9.]+ GiB of pinned RAM|[0-9]+ MiB of VRAM free with everything loaded[^\"]{0,50}|[0-9]+ of the prompt path's [0-9]+ lendable slots keep their experts in RAM too" | tail -4 | tee -a "$VER"

echo "--- 标准负载（smoke）---" | tee -a "$VER"
timeout 900 python3 /home/cx/dptest/tools/strata-smoke-test.py 2>&1 | tail -12 | tee -a "$VER"

echo "--- 取证与基线比对 ---" | tee -a "$VER"
python3 /home/cx/dptest/tools/strata-perf-forensics.py --log "$LOG" --tail 4000 --json "$OUT/after-$TS.json" 2>&1 | tail -9 | tee -a "$VER"
python3 - "$BASE" "$OUT/after-$TS.json" <<'PY' 2>&1 | tee -a "$VER"
import json,sys
b=json.load(open(sys.argv[1])); a=json.load(open(sys.argv[2]))
def g(d,*ks):
    for k in ks:
        d=d.get(k) if isinstance(d,dict) else None
        if d is None: return None
    return d
chk=[]
def add(name, base, now, ok, note=""):
    chk.append((ok,name,base,now,note))
add("专家驻留未降级", g(b,"experts","resident_gib_last"), g(a,"experts","resident_gib_last"), (g(a,"experts","resident_gib_last") or 0)>=22.5, "需 ≥22.5 GiB")
add("文件层零读", g(b,"experts","blob_reads_last"), g(a,"experts","blob_reads_last"), (g(a,"experts","blob_reads_last")==0), "blob reads 应为 0")
bh,bn=g(b,"decode","generated_tok_s_p50"), g(a,"decode","generated_tok_s_p50")
add("decode 提升 ≥8%", bh, bn, (bh and bn and bn>=bh*1.08), f"需 ≥{round((bh or 0)*1.08,1)}")
hh,hn=g(b,"experts","hit_pct_p50"), g(a,"experts","hit_pct_p50")
add("命中率 +2pp", hh, hn, (hh and hn and hn>=hh+2), f"需 ≥{round((hh or 0)+2,1)}%")
kh=g(b,"kv_stream","pinned_gib"); kn=g(a,"kv_stream","pinned_gib")
add("KV pinned 未增大", kh, kn, (kh is None or kn is None or kn<=kh+0.05), "q4_0 应下降")
print("\n  ┌─ 验收结论 ────────────────────────────────")
ok_all=True
for ok,name,bv,nv,note in chk:
    if bv is None:
        print(f"  │ SKIP  {name:<16} 基线缺失（旧基线无此字段）→ 现在 {nv}   ({note})")
        continue
    ok_all = ok_all and ok
    print(f"  │ {'PASS' if ok else 'FAIL'}  {name:<16} 基线 {bv} → 现在 {nv}   ({note})")
print(f"  └─ 总体: {'✅ 全部通过' if ok_all else '⚠️ 有未通过项，检查上面的判据'}")
PY
echo "  报告: $VER" | tee -a "$VER"
