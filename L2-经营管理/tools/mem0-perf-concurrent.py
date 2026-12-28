#!/usr/bin/env python3
"""TSK-DEL-0341 R1 验收：并发读下 /list 的 p99 是否被 /search 拖累（读写锁效果）。"""
import argparse, concurrent.futures as cf, json, statistics, time, urllib.request, urllib.error, os

def call(url, method="GET", body=None, timeout=60):
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("X-AG-ID", "perf-conc")
    if data: req.add_header("Content-Type", "application/json")
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read(); return (time.perf_counter() - t0) * 1000, True
    except Exception:
        return (time.perf_counter() - t0) * 1000, False

ap = argparse.ArgumentParser()
ap.add_argument("--base", default="http://127.0.0.1:8766")
ap.add_argument("--searchers", type=int, default=6)
ap.add_argument("--list-calls", type=int, default=20)
ap.add_argument("--search-calls", type=int, default=6)
a = ap.parse_args()

def list_worker(_):
    return [call(a.base + "/list?user_id=vcompany&limit=20") for _ in range(a.list_calls)]

def search_worker(_):
    return [call(a.base + "/search", "POST", {"query": "TSK-DEL-20261160", "scope": "all", "limit": 5, "user_id": "vcompany"})
            for _ in range(a.search_calls)]

t0 = time.perf_counter()
with cf.ThreadPoolExecutor(max_workers=a.searchers + 1) as ex:
    fl = ex.submit(list_worker, 0)
    fs = [ex.submit(search_worker, i) for i in range(a.searchers)]
    list_res = fl.result()
    search_res = [f.result() for f in fs]
elapsed = (time.perf_counter() - t0) * 1000

lm = sorted(m for m, ok in list_res)
sm = sorted(m for r in search_res for m, ok in r)
# 2026-11-18 开发席指出：全量样本 p50 混入「队列从空到积压」的累积。
# 另取每线程第 1 次（队列起始态）→ start_p50，两条一起看才分得清排队乘数与队列累积。
fm = sorted(r[0][0] for r in search_res if r)
def q(xs, p):
    return round(xs[min(len(xs) - 1, int(len(xs) * p))], 1) if xs else None
print(json.dumps({
    "elapsed_ms": round(elapsed, 1),
    "list": {"n": len(lm), "p50": q(lm, .5), "p95": q(lm, .95), "p99": q(lm, .99), "max": round(max(lm), 1),
             "fail": sum(1 for _, ok in list_res if not ok)},
    "search": {"n": len(sm), "start_p50": q(fm, .5), "p50": q(sm, .5), "p95": q(sm, .95), "max": round(max(sm), 1),
               "fail": sum(1 for r in search_res for _, ok in r if not ok)},
}, ensure_ascii=False))
print("R1 判据 list p99<=500ms →", "PASS" if lm and q(lm, .99) <= 500 else "FAIL")
