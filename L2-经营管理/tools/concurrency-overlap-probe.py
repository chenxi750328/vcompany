#!/usr/bin/env python3
"""Concurrency probe that measures OVERLAP, not just wall clock.

Scope decision (2026-10-06, 总裁): the local concurrency probe is limited to
Strata. OLLAMA 27B is designed for concurrency = 1 by default, because on this
machine Strata and the 27B llama-server are mutually exclusive: Strata resident
uses 19,778 MiB VRAM, 27B-64k needs 15,224 MiB, GPU total is 24,564 MiB. They
cannot both be loaded.

Why this exists: two earlier probes gave contradictory answers.
  - max_tokens=8  -> "serialized"  (wrong: tiny requests are dominated by
    prefill/scheduling overhead)
  - max_tokens=400, throughput ratio only -> "linear scaling" (unstable:
    the c1 baseline was not actually warm)

The defensible measurement records each request's start/end timestamp and
computes overlap = sum(per-request latency) / wall.
  overlap ~= 1   -> requests were queued one after another (serialized)
  overlap  > 1.5 -> requests genuinely ran at the same time (parallel)

It also reports the aggregate decode ceiling (output tokens / wall), which is
the number that actually decides how many sessions a backend instance can carry.

Usage:
  python3 tools/concurrency-overlap-probe.py --backend strata --n 4 --max-tokens 500
  python3 tools/concurrency-overlap-probe.py --backend ollama --model qwen3:14b --n 2 --max-tokens 400
Writes: tools/concurrency-overlap-result.json
"""
from __future__ import annotations

import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

PROMPT = "Write a 500-word essay about KV cache quantization."
OUT = "tools/concurrency-overlap-result.json"


def call_strata(model: str, max_tokens: int):
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": PROMPT}],
        "max_tokens": max_tokens,
        "stream": False,
    }).encode()
    start = time.time()
    try:
        d = json.loads(urllib.request.urlopen(
            "http://127.0.0.1:8080/v1/chat/completions", body, timeout=300).read())
        return start, time.time(), d.get("usage", {}).get("completion_tokens", 0), None
    except Exception as e:
        return start, time.time(), -1, str(e)[:120]


def call_ollama(model: str, max_tokens: int):
    body = json.dumps({
        "model": model,
        "prompt": PROMPT,
        "max_tokens": max_tokens,
        "stream": False,
    }).encode()
    start = time.time()
    try:
        d = json.loads(urllib.request.urlopen(
            "http://127.0.0.1:11434/api/generate", body, timeout=300).read())
        return start, time.time(), d.get("eval_count", 0), None
    except Exception as e:
        return start, time.time(), -1, str(e)[:120]


def bench(fn, n: int) -> dict:
    with ThreadPoolExecutor(max_workers=n) as ex:
        t0 = time.time()
        res = list(ex.map(lambda _: fn(), range(n)))
        wall = time.time() - t0
    lat = [r[1] - r[0] for r in res]
    toks = sum(r[2] for r in res if r[2] > 0)
    fails = sum(1 for r in res if r[2] < 0)
    overlap = (sum(lat) / wall) if wall else 0
    return {
        "n": n,
        "wall": round(wall, 2),
        "outTokens": toks,
        "aggregateTokPerSec": round(toks / wall, 2) if wall else 0,
        "overlap": round(overlap, 2),
        "failures": fails,
        "requests": [{"start": round(r[0] - t0, 2), "end": round(r[1] - t0, 2),
                      "tokens": r[2], "error": r[3]} for r in res],
        "verdict": "parallel" if overlap > 1.5 else "serialized",
    }


def main() -> int:
    ap = _UP()
    ap.add_argument("--backend", default="strata")
    ap.add_argument("--model", default="qwen3.8-flash-next-q2_0")
    ap.add_argument("--n", type=int, default=4)
    ap.add_argument("--max-tokens", type=int, default=500)
    args = ap.parse_args()

    if args.backend == "strata":
        fn = lambda: call_strata(args.model, args.max_tokens)
    else:
        fn = lambda: call_ollama(args.model, args.max_tokens)

    fn()  # warm-up so cold model load is not measured

    single = bench(fn, 1)
    multi = bench(fn, args.n)

    result = {
        "ts": time.time(),
        "backend": args.backend,
        "model": args.model,
        "maxTokens": args.max_tokens,
        "single": single,
        "multi": multi,
        "aggregateCeilingTokPerSec": multi["aggregateTokPerSec"],
        "perSessionTokPerSec": round(multi["aggregateTokPerSec"] / args.n, 2) if args.n else 0,
    }

    # Keep every run: append to a list so earlier (and contradictory) measurements
    # stay auditable instead of being overwritten.
    runs = []
    try:
        with open(OUT, encoding="utf-8") as f:
            loaded = json.load(f)
        runs = loaded if isinstance(loaded, list) else [loaded]
    except Exception:
        runs = []
    runs.append(result)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(runs, f, ensure_ascii=False, indent=1)

    print(f"{args.backend} {args.model}  n=1: wall={single['wall']}s "
          f"aggregate={single['aggregateTokPerSec']} tok/s overlap={single['overlap']}")
    print(f"{args.backend} {args.model}  n={args.n}: wall={multi['wall']}s "
          f"aggregate={multi['aggregateTokPerSec']} tok/s overlap={multi['overlap']} "
          f"verdict={multi['verdict']} failures={multi['failures']}")
    for r in multi["requests"]:
        print(f"   req start={r['start']} end={r['end']} tok={r['tokens']}"
              + (f" ERROR={r['error']}" if r["error"] else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
