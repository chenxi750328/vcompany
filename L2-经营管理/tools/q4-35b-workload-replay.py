#!/usr/bin/env python3
"""按真实业务分布（prompt/output token 分位）在 35B(8123) 上逐格计时，拟合两段速率，再外推全分布。
口径与实际 DSH 一致：/v1/chat/completions、思考默认开、单槽串行、不并发。
"""
import json, os, statistics as st, time, urllib.request

CORPUS = '/tmp/q4bench/long126k.txt'
def corpus():
    return open(CORPUS, encoding='utf-8', errors='replace').read()

def make_prompt(c, tokens):
    # 中文按 ~1 字/token，直接切前 N 字
    s = c[:tokens]
    while len(s) < tokens:
        s += c[:tokens - len(s)]
    return s

def call(prompt, max_out, port=8123):
    body = {"model": "qwen4", "messages": [{"role": "user", "content": prompt}],
            "temperature": 0, "max_tokens": max_out}
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions",
                                data=json.dumps(body).encode(),
                                headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=1800) as r:
        d = json.loads(r.read())
    dt = time.time() - t0
    u = d["usage"]
    return {"wall": dt, "prompt": u["prompt_tokens"], "out": u["completion_tokens"],
            "cached": (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0)}

c = corpus()
CELLS = [(780, 600), (8192, 1200), (32768, 2000), (68242, 4340), (81731, 8000)]
res = []
for p, o in CELLS:
    r = call(make_prompt(c, p), o)
    r["target"] = (p, o)
    res.append(r)
    print(f"prompt≈{p:>6} out≈{o:>5} → 实测 prompt={r['prompt']:>6} out={r['out']:>5} "
          f"cached={r['cached']:>6} wall={r['wall']:>6.1f}s")
json.dump(res, open('/tmp/q4bench/replay-35b.json', 'w'), ensure_ascii=False, indent=1)
# 拟合：wall = a + p/prefill + out/decode（最小二乘太麻烦，用两点解）
import itertools
best = None
for i, j in itertools.combinations(range(len(res)), 2):
    A, B = res[i], res[j]
    # 解 2 元一次方程
    dp1, do1 = A["prompt"], A["out"]
    dp2, do2 = B["prompt"], B["out"]
    det = dp1 * do2 - dp2 * do1
    if abs(det) < 1e-6:
        continue
    t1, t2 = A["wall"], B["wall"]
    x = (t1 * do2 - t2 * do1) / det          # 1/prefill
    y = (dp1 * t2 - dp2 * t1) / det          # 1/decode
    if x <= 0 or y <= 0:
        continue
    err = 0
    for k in range(len(res)):
        pred = res[k]["prompt"] * x + res[k]["out"] * y
        err += (pred - res[k]["wall"]) ** 2
    if best is None or err < best[0]:
        best = (err, 1 / x, 1 / y)
if best:
    _, pre, dec = best
    print(f"\n拟合：prefill≈{pre:,.0f} tok/s   decode≈{dec:,.0f} tok/s  (n={len(res)})")
