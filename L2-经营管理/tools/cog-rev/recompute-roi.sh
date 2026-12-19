#!/usr/bin/env bash
# 只读复算：成本账本 + Strata/Ollama 吞吐显存 + 认知层收益探针（WO-REV 价值与 ROI）
set -euo pipefail
export NO_PROXY='127.0.0.1,localhost'
NVIDIA="${NVIDIA:-/usr/lib/wsl/lib/nvidia-smi}"
ROOT="/home/cx/dptest"
PRICING="${ROOT}/reviews-site/data/pricing.json"
ROUTES="${ROOT}/reviews-site/data/subagent-routes.json"
TS="$(date '+%Y-%m-%d %H:%M:%S %Z')"

echo "=== WO-REV ROI recompute @ ${TS} ==="

echo "--- GPU ---"
if [[ -x "$NVIDIA" ]]; then
  "$NVIDIA" --query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu --format=csv,noheader
else
  nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu --format=csv,noheader
fi

echo "--- pricing.json ---"
python3 -m json.tool "$PRICING"

echo "--- token ledger (same formula as reviews-site/serve.py _usage) ---"
python3 - <<PY
import json
from pathlib import Path
price = json.load(open("$PRICING"))
routes = json.load(open("$ROUTES"))
LOCAL = {"strata", "ollama", "local", "flash-next"}
tin = tout = rin = rout = 0
for r in routes:
    p = r.get("provider") or "unknown"
    i, o = r.get("inputTokens") or 0, r.get("outputTokens") or 0
    if p in LOCAL:
        tin += i; tout += o
    else:
        rin += i; rout += o
remote = (price.get("models") or {}).get("remote", {})
pin, pout = remote.get("input_per_m"), remote.get("output_per_m")
cost = None
if pin is not None and pout is not None:
    cost = round(rin / 1e6 * pin + rout / 1e6 * pout, 2)
print("local_in", tin, "local_out", tout)
print("remote_in", rin, "remote_out", rout)
print("remote_unit_price_set", pin is not None and pout is not None)
print("remote_cost_total_CNY", cost)
if pin is not None and pout is not None:
    avoided = round((tin + tout) / 1e6 * ((pin + pout) / 2), 2)
    print("counterfactual_if_local_were_remote_blended_CNY", avoided, "(illustrative: uses same remote rate for in+out)")
PY

echo "--- Strata /health + /metrics summary ---"
curl -sf --noproxy '*' --max-time 5 http://127.0.0.1:8080/health | python3 -m json.tool
curl -sf --noproxy '*' --max-time 5 http://127.0.0.1:8080/metrics -o /tmp/strata-metrics-roi.json
python3 - <<'PY'
import json, statistics as st
d = json.load(open("/tmp/strata-metrics-roi.json"))
eng = d.get("engine", {})
print("engine vram_free_mib", eng.get("vram_free_mib"), "arena_mib", eng.get("arena_mib"),
      "expert_cache_mib", eng.get("expert_cache_mib"), "kv", eng.get("kv"), "kv_resident", eng.get("kv_resident"))
req = d.get("requests") or []
if req:
    dec = [r["decode_tok_s"] for r in req if r.get("decode_tok_s")]
    pre = [r["prompt_ms"] for r in req if r.get("prompt_ms")]
    print("metrics_window n", len(req), "decode_tok_s_p50", round(st.median(dec), 2), "prompt_ms_p50", round(st.median(pre), 1))
else:
    print("metrics_window n 0")
PY

echo "--- Ollama /api/ps ---"
curl -sf --noproxy '*' --max-time 5 http://127.0.0.1:11434/api/ps | python3 -m json.tool

echo "--- tokbench (64K vs 128K decode, fixed 42010 prompt) ---"
tail -4 "${ROOT}/benchmarks/tokbench.log" 2>/dev/null || echo "(missing tokbench.log)"

echo "--- COG benefit probes (scenario-30) ---"
MECH="${ROOT}/tools/cog-tr2/mech"
LOG="${MECH}/scenario-30-session.log"
TRACE="${MECH}/scenario-30-trace.jsonl"
if [[ -f "$LOG" && -f "$TRACE" ]]; then
  grep -cE '记住|记一笔|保存记忆|/remember' "$LOG" | xargs -I{} echo "manual_sediment_commands {}" 
  grep -c '"event":"write"' "$TRACE" | xargs -I{} echo "auto_write_events {}"
  grep -c '"event":"inject"' "$TRACE" | xargs -I{} echo "inject_events {}"
  grep -c '"event":"recall"' "$TRACE" | xargs -I{} echo "recall_events {}"
  grep -c '"reason":"no_hit"' "$TRACE" | xargs -I{} echo "skip_no_hit {}"
fi

echo "--- marathon inject p95 (R-COG-07) ---"
python3 -c "import json;d=json.load(open('${ROOT}/tools/cog-tr2/mech/RESULT-marathon.json'));print('inject_p95', {k:v['tokens']['p95'] for k,v in d['runs'].items()})"

echo "=== done ==="
