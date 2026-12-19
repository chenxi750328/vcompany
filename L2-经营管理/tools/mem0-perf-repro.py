#!/usr/bin/env python3
"""TSK-DEL-0341 ① 复现脚本：mem0 /list·/search 在真实数据量下的超时率与耗时分布。

用法:
  python3 tools/mem0-perf-repro.py --base http://127.0.0.1:8766 --n 20 --timeout 30
  python3 tools/mem0-perf-repro.py --mode list --n 20 --uid vcompany
  python3 tools/mem0-perf-repro.py --out reports/evidence/mem0-perf-baseline.json

判据（本脚本输出）:
  - 逐次调用耗时（ms）、超时次数、超时率
  - 每端点 p50/p95/max（分位数）
  - 结论行：超时率 0 且 p95 <= --p95-budget（默认 2000ms）→ PASS

只读：GET /list、POST /search 均为读操作，不改任何记忆数据。
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time
import urllib.error
import subprocess
import urllib.request

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

KEY_FILE = os.path.expanduser("~/.dsh-02/storages/mem0-api-key.txt")


def _auth():
    try:
        return open(KEY_FILE, encoding="utf-8").read().strip()
    except Exception:
        return ""


def _call(url, method="GET", body=None, timeout=30, ag="perf-repro"):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("X-AG-ID", ag)
    if data:
        req.add_header("Content-Type", "application/json")
    key = _auth()
    if key:
        req.add_header("Authorization", "Bearer " + key)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = r.read()
            dt = (time.perf_counter() - t0) * 1000
            n = 0
            try:
                d = json.loads(payload)
                items = d.get("items") or d.get("results") or d.get("memories") or []
                n = len(items) if isinstance(items, list) else 0
            except Exception:
                pass
            return {"ok": True, "ms": dt, "status": r.status, "n": n, "error": ""}
    except urllib.error.HTTPError as e:
        dt = (time.perf_counter() - t0) * 1000
        return {"ok": False, "ms": dt, "status": e.code, "n": 0, "error": "HTTP %s" % e.code}
    except Exception as e:
        dt = (time.perf_counter() - t0) * 1000
        kind = "TIMEOUT" if "timed out" in str(e).lower() else type(e).__name__
        return {"ok": False, "ms": dt, "status": 0, "n": 0, "error": "%s: %s" % (kind, str(e)[:80])}


def _proc_cpu_ms(pid):
    """读 /proc/<pid>/stat 的 utime+stime（毫秒）。用于「与宿主机负载无关」的算法指标。"""
    try:
        with open("/proc/%d/stat" % pid, "rb") as f:
            parts = f.read().split()
        utime, stime = int(parts[13]), int(parts[14])
        return (utime + stime) * 1000.0 / os.sysconf("SC_CLK_TCK")
    except Exception:
        return None


def _mem0_pid():
    try:
        out = subprocess.run(["pgrep", "-f", "mem0-api.py --port"], capture_output=True, text=True).stdout.split()
        return int(out[0]) if out else None
    except Exception:
        return None


def _stats(rows):
    if not rows:
        return {}
    xs = sorted(r["ms"] for r in rows)
    def q(p):
        if not xs:
            return 0.0
        i = min(len(xs) - 1, max(0, int(round((len(xs) - 1) * p))))
        return xs[i]
    timeouts = sum(1 for r in rows if not r["ok"] and "TIMEOUT" in r["error"])
    return {
        "calls": len(rows),
        "ok": sum(1 for r in rows if r["ok"]),
        "fail": sum(1 for r in rows if not r["ok"]),
        "timeouts": timeouts,
        "timeout_rate": round(timeouts / len(rows), 4),
        "error_rate": round(sum(1 for r in rows if not r["ok"]) / len(rows), 4),
        "p50_ms": round(q(0.50), 1), "p95_ms": round(q(0.95), 1), "p99_ms": round(q(0.99), 1),
        "max_ms": round(max(xs), 1), "mean_ms": round(statistics.fmean(xs), 1),
    }


def main():
    ap = _UP()
    ap.add_argument("--base", default="http://127.0.0.1:8766")
    ap.add_argument("--mode", choices=["both", "list", "search"], default="both")
    ap.add_argument("--n", type=int, default=20, help="每个端点的调用次数")
    ap.add_argument("--timeout", type=float, default=30.0, help="单次调用超时（秒）")
    ap.add_argument("--uid", default="vcompany", help="/list 的 user_id；/search 的 scope=all")
    ap.add_argument("--query", default="TSK-DEL-20261160", help="/search 查询词（标识符命中路径）")
    ap.add_argument("--p95-budget", type=float, default=2000.0, help="p95 预算（ms），PASS 判据")
    ap.add_argument("--out", default="", help="结果 JSON 落盘路径")
    a = ap.parse_args()
    _pid = _mem0_pid()
    _cpu0 = _proc_cpu_ms(_pid) if _pid else None

    base = a.base.rstrip("/")
    results = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "base": base,
               "n_per_endpoint": a.n, "timeout_sec": a.timeout, "uid": a.uid, "query": a.query}

    if a.mode in ("both", "list"):
        url = "%s/list?user_id=%s&limit=50" % (base, a.uid)
        rows = [_call(url, timeout=a.timeout) for _ in range(a.n)]
        results["list"] = {"stats": _stats(rows), "samples": rows}
        print("LIST  ", json.dumps(results["list"]["stats"], ensure_ascii=False))

    if a.mode in ("both", "search"):
        url = base + "/search"
        body = {"query": a.query, "scope": "all", "limit": 5, "user_id": a.uid}
        rows = [_call(url, method="POST", body=body, timeout=a.timeout) for _ in range(a.n)]
        results["search"] = {"stats": _stats(rows), "samples": rows}
        print("SEARCH", json.dumps(results["search"]["stats"], ensure_ascii=False))

    _cpu1 = _proc_cpu_ms(_pid) if _pid else None
    if _cpu0 is not None and _cpu1 is not None:
        total_calls = sum(1 for k in ("list", "search") if k in results) * a.n
        results["cpu_ms_per_call"] = round((_cpu1 - _cpu0) / max(1, total_calls), 1)
        results["cpu_pid"] = _pid
        print("CPU(ms/次, 与宿主机负载无关):", results["cpu_ms_per_call"])

    verdict = {}
    for k in ("list", "search"):
        if k in results:
            s = results[k]["stats"]
            verdict[k] = (s["timeout_rate"] == 0 and s["p95_ms"] <= a.p95_budget)
    results["verdict"] = verdict
    results["pass"] = all(verdict.values()) if verdict else False
    results["p95_budget_ms"] = a.p95_budget
    print("VERDICT", {"p95_budget_ms": a.p95_budget, "per_endpoint": verdict, "pass": results["pass"]})

    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        json.dump(results, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("written", a.out)
    return 0 if results["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
