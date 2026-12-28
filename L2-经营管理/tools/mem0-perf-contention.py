#!/usr/bin/env python3
"""TSK-DEL-0345 ① 争核影响曲线：ollama 运行 vs 暂停（SIGSTOP）× 不同 /search 并发度。

输出每格的 /list p99、/search p50/p95，并落 JSON。全程 finally 里 SIGCONT 恢复 ollama。
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import os
import signal
import subprocess
import time
import urllib.request

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "http://127.0.0.1:8766"


def call(path, body=None, timeout=90):
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(BASE + path, data=data, method="POST" if body else "GET")
    req.add_header("X-AG-ID", "contention")
    if data:
        req.add_header("Content-Type", "application/json")
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read()
            return (time.perf_counter() - t0) * 1000, True
    except Exception:
        return (time.perf_counter() - t0) * 1000, False


def q(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(len(xs) * p))], 1)


def llama_pids():
    try:
        out = subprocess.run(["pgrep", "-x", "llama-server"], capture_output=True, text=True).stdout.split()
        return [int(x) for x in out]
    except Exception:
        return []


def measure(searchers: int, list_calls: int, search_calls: int):
    def list_worker(_):
        return [call("/list?user_id=vcompany&limit=20") for _ in range(list_calls)]

    def search_worker(_):
        return [call("/search", {"query": "TSK-DEL-20261160", "scope": "all", "limit": 5,
                                 "user_id": "vcompany"}) for _ in range(search_calls)]

    with cf.ThreadPoolExecutor(max_workers=searchers + 1) as ex:
        fl = ex.submit(list_worker, 0)
        fs = [ex.submit(search_worker, i) for i in range(searchers)]
        lr = fl.result()
        sr = [f.result() for f in fs]
    lm = [m for m, _ in lr]
    sm = [m for r in sr for m, _ in r]
    return {
        "searchers": searchers,
        "list_p50": q(lm, .5), "list_p95": q(lm, .95), "list_p99": q(lm, .99),
        "search_p50": q(sm, .5), "search_p95": q(sm, .95), "search_max": round(max(sm), 1) if sm else None,
        "fail": sum(1 for _, ok in lr if not ok) + sum(1 for r in sr for _, ok in r if not ok),
    }


def main():
    ap = _UP()
    ap.add_argument("--searchers", default="1,2")
    ap.add_argument("--list-calls", type=int, default=10)
    ap.add_argument("--search-calls", type=int, default=4)
    ap.add_argument("--out", default="reports/evidence/TSK-DEL-0345-contention-curve-20261118.json")
    a = ap.parse_args()
    levels = [int(x) for x in a.searchers.split(",") if x.strip()]
    rows = []
    pids = llama_pids()
    try:
        for cond in ("ollama_running", "ollama_paused"):
            if cond == "ollama_paused":
                for p in pids:
                    try:
                        os.kill(p, signal.SIGSTOP)
                    except Exception as e:
                        print("SIGSTOP 失败", p, e)
                time.sleep(2)
            for s in levels:
                r = measure(s, a.list_calls, a.search_calls)
                r["condition"] = cond
                rows.append(r)
                print("%-14s searchers=%d | list p99=%-7s | search p50=%-7s p95=%-7s | fail=%d"
                      % (cond, s, r["list_p99"], r["search_p50"], r["search_p95"], r["fail"]))
    finally:
        for p in pids:
            try:
                os.kill(p, signal.SIGCONT)
            except Exception:
                pass
        time.sleep(1)
        live = llama_pids()
        st = [subprocess.run(["ps", "-o", "stat=", "-p", str(p)], capture_output=True, text=True).stdout.strip()
              for p in live]
        print("恢复核验: 进程 %s 状态 %s" % (live, st))

    payload = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "rows": rows}
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        json.dump(payload, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("written", a.out)


if __name__ == "__main__":
    main()
