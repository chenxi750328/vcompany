#!/usr/bin/env python3
"""Local backend concurrency probe.

DEPRECATED — 作废，不得作为判据真源。
原因：本探针用 max_tokens=8 的极短请求，测出的是 prefill/调度开销主导的调度噪声，
不是后端并发能力。它得出的「strata ratio 0.31 → 串行排队」结论已被推翻。
真源改为 tools/concurrency-overlap-probe.py（逐请求 start/end 时间戳 + 重叠因子）。
保留本文件只为留痕，不用于门禁或工单验收。

Answers one question with numbers: does a local backend actually run N requests
in parallel, or does it queue them?

IMPORTANT correction (2026-10-06, found by re-measuring): request shape decides
the answer. With max_tokens=8 the measurement is dominated by prefill/scheduling
overhead, and throughput *drops* with concurrency even on a backend that has a
worker pool. With realistic agent-sized outputs (max_tokens=400) Strata scales
nearly linearly. A probe with tiny requests therefore produces a false "serialized"
verdict. This probe now uses realistic output length by default.

Method: warm the model first (so cold-load time is not counted), then fire
concurrency=1 and concurrency=N with identical prompts, and compare aggregate
decode throughput (output tokens / wall clock).

Verdict rule (stated up front so it cannot be moved after the fact):
  throughput(N) >= 1.8 * throughput(1)  -> parallel
  throughput(N) <  1.8 * throughput(1)  -> serialized queue

Usage: python3 tools/concurrency-probe.py [--models qwen3:14b]
                                         [--n 3] [--max-tokens 400]
Writes: tools/concurrency-probe-result.json
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

OLLAMA = "http://127.0.0.1:11434/api/generate"
STRATA = "http://127.0.0.1:8080/v1/chat/completions"
OUT = "tools/concurrency-probe-result.json"
PROMPT = "Write a 300-word paragraph about memory caching."


def lane_active() -> bool:
    """llama-kv-lanes(8093, 27B@128K) 是否在服务。

    27B 位已被 lane 独占（~23.8GB / 24GB）；此时再让 ollama 加载任何 27B 变体
    都会双向页换（实测 lane 生成 25 -> 1.1 tok/s）。本探针直接拒绝这种组合。
    """
    try:
        import subprocess
        r = subprocess.run(["systemctl", "is-active", "llama-kv-lanes"],
                           capture_output=True, text=True, timeout=5)
        return (r.stdout or "").strip() == "active"
    except Exception:
        return False


def ollama_call(model: str, max_tokens: int) -> tuple[float, int]:
    body = json.dumps({
        "model": model,
        "prompt": PROMPT,
        "max_tokens": max_tokens,
        "stream": False,
    }).encode()
    t = time.time()
    try:
        d = json.loads(urllib.request.urlopen(OLLAMA, body, timeout=300).read())
        return time.time() - t, d.get("eval_count", 0)
    except Exception:
        return time.time() - t, -1


def strata_call(max_tokens: int) -> tuple[float, int]:
    body = json.dumps({
        "model": "qwen3.8-flash-next-q2_0",
        "messages": [{"role": "user", "content": PROMPT}],
        "max_tokens": max_tokens,
        "stream": False,
    }).encode()
    t = time.time()
    try:
        d = json.loads(urllib.request.urlopen(STRATA, body, timeout=300).read())
        return time.time() - t, d.get("usage", {}).get("completion_tokens", 0)
    except Exception:
        return time.time() - t, -1


def run(fn, n: int) -> dict:
    with ThreadPoolExecutor(max_workers=n) as ex:
        t0 = time.time()
        res = [fn() for _ in range(n)]
        wall = time.time() - t0
    toks = sum(r[1] for r in res if r[1] > 0)
    return {"n": n, "wall": round(wall, 2), "latencies": [round(r[0], 2) for r in res],
            "outTokens": toks, "decodeTokPerSec": round(toks / wall, 2) if wall else 0}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="qwen3:14b")
    ap.add_argument("--n", type=int, default=3)
    ap.add_argument("--max-tokens", type=int, default=400)
    args = ap.parse_args()

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    if any("27b" in m for m in models) and lane_active():
        print("[refuse] llama-kv-lanes(8093) 正在服务且占用 ~23.8GB；"
              "此时加载 ollama 27B 会双向页换。\n"
              "         27B 请走统一入口 8310（→8093）；如确需 ollama 侧 27B，"
              "先 `llm-switch` 停 lane 再跑本探针。")
        return 3

    results = []

    for model in models:
        ollama_call(model, args.max_tokens)  # warm-up: load model, exclude cold-start
        c1 = run(lambda: ollama_call(model, args.max_tokens), 1)
        cN = run(lambda: ollama_call(model, args.max_tokens), args.n)
        ratio = cN["decodeTokPerSec"] / c1["decodeTokPerSec"] if c1["decodeTokPerSec"] else 0
        results.append({
            "backend": f"ollama {model}",
            "c1": c1["wall"], "cN": args.n, "wall": cN["wall"],
            "decodeTokPerSec": cN["decodeTokPerSec"], "c1_decodeTokPerSec": c1["decodeTokPerSec"],
            "ratio": round(ratio, 2),
            "verdict": "parallel" if ratio >= 1.8 else "serialized queue",
        })

    strata_call(args.max_tokens)
    c1 = run(lambda: strata_call(args.max_tokens), 1)
    cN = run(lambda: strata_call(args.max_tokens), args.n)
    ratio = cN["decodeTokPerSec"] / c1["decodeTokPerSec"] if c1["decodeTokPerSec"] else 0
    results.append({
        "backend": "strata qwen3.8-flash-next-q2_0",
        "c1": c1["wall"], "cN": args.n, "wall": cN["wall"],
        "decodeTokPerSec": cN["decodeTokPerSec"], "c1_decodeTokPerSec": c1["decodeTokPerSec"],
        "ratio": round(ratio, 2),
        "verdict": "parallel" if ratio >= 1.8 else "serialized queue",
    })

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"ts": time.time(), "n": args.n, "maxTokens": args.max_tokens,
                   "prompt": PROMPT, "results": results}, f, ensure_ascii=False, indent=1)

    for r in results:
        print(f"{r['backend']:38} c1={r['c1']}s  c{r['cN']}={r['wall']}s  "
              f"decode {r['c1_decodeTokPerSec']} -> {r['decodeTokPerSec']} tok/s  "
              f"ratio={r['ratio']}  {r['verdict']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
