#!/usr/bin/env python3
"""strata-fixed-smoke —— 固定口径 smoke（基线与变体必须同请求形状）

3 条相同请求 × 400 token，串行；指标优先取【engine 自报】的逐请求数据
(GET /metrics 的 requests[])，因此与日志 parser 同源，不引入我自己的 overlap 口径。

用法:
  strata-fixed-smoke.py --tag baseline --out /mnt/h/runbook/strata-ab/fixed-baseline.json
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
import urllib.request

BASE = "http://127.0.0.1:8080"
MODEL = "qwen3.8-flash-next-q2_0"
PROMPT = ("用三句话解释：为什么把 KV cache 从 int8 换成 q4_0 会减少显存占用，"
          "但可能影响解码质量。要求：不要列举，直接给结论。")
N_REQ = 3
MAX_TOKENS = 400


def _post(path: str, body: dict, timeout: int = 600) -> tuple[dict, float]:
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read()), time.time() - t0


def _get(path: str, timeout: int = 15) -> dict:
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read())


def _engine_mem() -> dict:
    """engine 进程的内存拆解——RSS 不是单一量：
    Strata 的 RSS 大头是 cudaHostAlloc 页锁，体现在 RssShmem（实测 ~24 GiB），
    不是 RssAnon。--kv q4_0 的价值要看它是否减少 RssShmem（真省内存）还是只减 VRAM。"""
    import subprocess
    out = {}
    try:
        pid = subprocess.run(["pgrep", "-f", "engine/strata --serve"],
                             capture_output=True, text=True).stdout.split()
        if not pid:
            return out
        st = open(f"/proc/{pid[0]}/status", encoding="utf-8", errors="replace").read()
        for line in st.splitlines():
            k, _, v = line.partition(":")
            if k in ("VmRSS", "RssAnon", "RssFile", "RssShmem", "VmSwap", "VmPin"):
                kb = int(v.strip().split()[0]) if v.strip().split() else 0
                out[k] = kb // 1024          # MiB
        out["engine_pid"] = int(pid[0])
        if out.get("VmRSS"):
            out["pinned_share_pct"] = round(out.get("RssShmem", 0) / out["VmRSS"] * 100, 1)
    except Exception as e:
        out["error"] = str(e)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=10)
    args = ap.parse_args()

    engine_cfg = {}
    try:
        engine_cfg = _get("/metrics").get("engine", {})
    except Exception:
        pass

    wall0 = time.time()
    client = []
    for i in range(args.n):
        d, dt = _post("/v1/chat/completions", {
            "model": MODEL,
            "messages": [{"role": "user", "content": PROMPT}],
            "max_tokens": MAX_TOKENS,
            "temperature": 0,
        })
        u = d.get("usage") or {}
        client.append({"i": i, "wall_s": round(dt, 3), "prompt_tokens": u.get("prompt_tokens"),
                       "completion_tokens": u.get("completion_tokens")})
        print(f"  req{i+1}: wall={dt:.2f}s in={u.get('prompt_tokens')} out={u.get('completion_tokens')}", flush=True)

    wall = time.time() - wall0
    time.sleep(3)
    m = _get("/metrics")
    eng = (m.get("requests") or [])[:args.n]
    hw = m.get("hardware") or {}
    e = m.get("engine") or {}

    dec = [r.get("decode_tok_s") for r in eng if r.get("decode_tok_s")]
    pre = [round(r["prompt_read"] / (r["prompt_ms"] / 1000.0), 1)
           for r in eng if r.get("prompt_ms") and r.get("prompt_read")]
    out_tokens = sum(r.get("output_tokens") or 0 for r in eng)

    def pct(xs, q):
        """样本量 < 5 时不算高分位（QWFN1004 指出：3 个点算 p95 无意义）"""
        if not xs or len(xs) < 5:
            return None
        return round(sorted(xs)[max(0, int(len(xs) * q) - 1)], 1)

    summary = {
        "tag": args.tag,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "n_requests": args.n,
        "max_tokens": MAX_TOKENS,
        "prompt_tokens": [r.get("prompt_tokens") for r in eng],
        "reuse_ratio": [round(r.get("hit_rate"), 4) if r.get("hit_rate") is not None else None for r in eng],
        "decode_tok_s": dec,
        "decode_min": round(min(dec), 1) if dec else None,
        "decode_p50": round(statistics.median(dec), 1) if dec else None,
        "decode_max": round(max(dec), 1) if dec else None,
        "decode_p95": pct(dec, 0.95),          # n<5 时为 null，避免伪精度
        "prefill_tok_s": pre,
        "prefill_min": round(min(pre), 1) if pre else None,
        "prefill_p50": round(statistics.median(pre), 1) if pre else None,
        "prefill_max": round(max(pre), 1) if pre else None,
        "agg_tok_s": round(out_tokens / wall, 2) if wall > 0 else None,   # 按实例聚合：总输出 token / 墙钟
        "first_req_wall_s": client[0]["wall_s"] if client else None,      # 冷启动会被这一项暴露
        "wall_s": round(wall, 2),
        "rss_mib": round((hw.get("ram_used") or 0) / 1048576),
        "gpu_used_mib": round((hw.get("gpu_mem_used") or 0) / 1048576),
        "gpu_total_mib": round((hw.get("gpu_mem_total") or 0) / 1048576),
        "vram_free_mib": e.get("vram_free_mib"),
        "kv": e.get("kv"),
        "expert_slots": e.get("expert_slots"),
        "expert_cache_mib": e.get("expert_cache_mib"),
        "engine_cfg_before": {k: engine_cfg.get(k) for k in ("kv", "expert_slots", "expert_cache_mib")},
        "engine_mem": _engine_mem(),   # VmRSS/RssShmem(页锁)/RssAnon/VmSwap 拆解
        "client": client,
        "engine_requests": eng,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    em = summary["engine_mem"]
    print(json.dumps({k: summary[k] for k in ("tag", "kv", "decode_min", "decode_p50", "decode_max",
                                              "prefill_p50", "agg_tok_s", "first_req_wall_s",
                                              "rss_mib", "gpu_used_mib", "vram_free_mib")},
                     ensure_ascii=False))
    print("  engine_mem:", json.dumps({k: em.get(k) for k in ("VmRSS", "RssShmem", "RssAnon", "VmSwap", "pinned_share_pct")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
