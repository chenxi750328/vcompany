#!/usr/bin/env python3
"""各 provider / model 的实测性能（TTFT、总延迟、TPS、缓存命中）。

数据源：DSH 会话日志（`~/.dsh-02/sessions/*/session-*/session.v4.jsonl.zstd`）
每条 assistant/message 带 `message.source={provider,model}`、`usage.*`、
`stream[].time`（首字节）；配合 `step/start` 得 TTFT 与总延迟。
GUI 的「会话统计」就是同一份数据算的 —— 本工具不另造打点，只做聚合。

同源纪律（2026-11-20 总裁令）：采集在采集器，Web 只读文件。
  python3 tools/provider-perf.py --out data/health/provider-perf.json   # 定时器调用
  curl 127.0.0.1:8300/api/provider-perf                                  # serve.py 只读上面那个文件

增量：按 (path, mtime, size) 缓存每个会话的紧凑行，只重解析变化过的文件，
后续每 2 分钟一跑只需几秒（首跑全量约 40s）。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from collections import defaultdict

SESS_ROOTS = [os.path.expanduser("~/.dsh-02/sessions"), os.path.expanduser("~/.dsh/sessions")]
CACHE = "/home/cx/dptest/data/health/provider-perf-cache.json"
OUT = "/home/cx/dptest/data/health/provider-perf.json"
KEEP_MS = 26 * 3600 * 1000


def session_files():
    out = []
    for root in SESS_ROOTS:
        out += glob.glob(os.path.join(root, "*", "session-*", "session.v4.jsonl.zstd"))
    return sorted(set(out))


def parse_file(path):
    """返回紧凑行 [t, provider, model, ttft, dur, gen, out, inp, cache]。"""
    try:
        raw = subprocess.run(["zstd", "-dc", path], capture_output=True, timeout=180).stdout
    except Exception:
        return []
    text = raw.decode("utf-8", "replace")
    starts, rows = {}, []
    for line in text.splitlines():
        if '"step/start"' in line:
            try:
                d = json.loads(line)
            except Exception:
                continue
            dd = d.get("data") or {}
            starts[(dd.get("turn"), dd.get("step"))] = d.get("time") or 0
        elif '"assistant/message"' in line:
            try:
                d = json.loads(line)
            except Exception:
                continue
            dd = d.get("data") or {}
            src = (dd.get("message") or {}).get("source") or {}
            if src.get("kind") != "model":
                continue
            usage = dd.get("usage") or {}
            out_tok = usage.get("outputTokens")
            if not isinstance(out_tok, int):
                continue
            t_end = d.get("time") or 0
            start = starts.get((dd.get("turn"), dd.get("step"))) or 0
            times = [e.get("time") for e in (dd.get("stream") or [])
                     if isinstance(e, dict) and isinstance(e.get("time"), int)]
            first = min(times) if times else 0
            last = max(times) if times else 0
            if not start:
                start = first or t_end
            rows.append([t_end,
                         src.get("provider") or "?",
                         src.get("model") or "?",
                         (first - start) if (first and first >= start) else -1,
                         max(0, t_end - start),
                         (last - first) if (first and last > first) else -1,
                         out_tok,
                         usage.get("inputTokens") or 0,
                         usage.get("cacheReadTokens") or 0])
    return rows


def load_cache():
    try:
        with open(CACHE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"ver": 1, "files": {}}


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def collect(now_ms):
    cache = load_cache()
    files_cache = cache.get("files") or {}
    new_files, all_rows, parsed = {}, [], 0
    for path in session_files():
        try:
            st = os.stat(path)
        except OSError:
            continue
        if st.st_mtime * 1000 < now_ms - KEEP_MS:
            continue
        sig = [int(st.st_mtime * 1000), st.st_size]
        ent = files_cache.get(path)
        if ent and ent.get("sig") == sig:
            rows = ent.get("rows") or []
        else:
            rows = parse_file(path)
            parsed += 1
        new_files[path] = {"sig": sig, "rows": rows}
        all_rows += rows
    save_json(CACHE, {"ver": 1, "files": new_files})
    all_rows = [r for r in all_rows if r[0] >= now_ms - KEEP_MS]
    return all_rows, parsed, len(new_files)


def pct(vals, q):
    if not vals:
        return None
    s = sorted(vals)
    return s[min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))]


def summarize(rows):
    g = defaultdict(lambda: {"n": 0, "ttft": [], "dur": [], "out": 0, "inp": 0, "cache": 0, "tps": []})
    for t, prov, model, ttft, dur, gen, out_tok, inp, cache in rows:
        b = g[(prov, model)]
        b["n"] += 1
        b["dur"].append(dur)
        b["out"] += out_tok
        b["inp"] += inp
        b["cache"] += cache
        if ttft >= 0:
            b["ttft"].append(ttft)
        if gen > 200 and out_tok > 0:
            b["tps"].append(out_tok / (gen / 1000.0))
    out = []
    for (prov, model), b in g.items():
        total_in = b["inp"] + b["cache"]
        out.append({
            "provider": prov,
            "model": model,
            "requests": b["n"],
            "ttft_p50_ms": pct(b["ttft"], 0.50),
            "ttft_p95_ms": pct(b["ttft"], 0.95),
            "lat_p50_ms": pct(b["dur"], 0.50),
            "lat_p95_ms": pct(b["dur"], 0.95),
            "tps_p50": round(pct(b["tps"], 0.50), 1) if b["tps"] else None,
            "out_tokens": b["out"],
            "in_tokens": b["inp"],
            "cache_hit_pct": round(b["cache"] / total_in * 100.0, 1) if total_in else None,
        })
    out.sort(key=lambda r: -r["requests"])
    return out


def fmt_ms(v):
    if v is None:
        return "—"
    return f"{v / 1000:.1f}s" if v >= 1000 else f"{v:.0f}ms"


def print_table(title, items):
    print(f"\n=== {title} ===")
    if not items:
        print("  （窗口内无请求）")
        return
    hdr = (f"{'provider':<18}{'model':<26}{'请求':>5}{'TTFT p50':>10}{'p95':>9}"
           f"{'总延迟 p50':>12}{'p95':>9}{'TPS':>7}{'缓存':>7}")
    print(hdr)
    print("-" * 108)
    for r in items:
        print(f"{r['provider']:<18}{r['model'][:25]:<26}{r['requests']:>5}"
              f"{fmt_ms(r['ttft_p50_ms']):>10}{fmt_ms(r['ttft_p95_ms']):>9}"
              f"{fmt_ms(r['lat_p50_ms']):>12}{fmt_ms(r['lat_p95_ms']):>9}"
              f"{(str(r['tps_p50']) if r['tps_p50'] is not None else '—'):>7}"
              f"{(str(r['cache_hit_pct']) + '%' if r['cache_hit_pct'] is not None else '—'):>7}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", help="写入文件（供 serve.py /api/provider-perf 读取）")
    ap.add_argument("--hours", type=float, default=1.0)
    args = ap.parse_args()

    now = int(time.time() * 1000)
    rows, parsed, nfiles = collect(now)
    roll_since = now - int(args.hours * 3600 * 1000)
    lt = time.localtime()
    day_since = int(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1)) * 1000)

    payload = {
        "generated_at": now,
        "sessions_scanned": nfiles,
        "sessions_reparsed": parsed,
        "windows": {
            f"last_{args.hours:g}h": {"since": roll_since,
                                      "providers": summarize([r for r in rows if r[0] >= roll_since])},
            "today": {"since": day_since,
                      "providers": summarize([r for r in rows if r[0] >= day_since])},
        },
    }
    if args.out:
        save_json(args.out, payload)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print_table(f"近 {args.hours:g} 小时", payload["windows"][f"last_{args.hours:g}h"]["providers"])
        print_table("今日累计", payload["windows"]["today"]["providers"])
        tot = sum(r["requests"] for r in payload["windows"]["today"]["providers"])
        print(f"\n今日合计 {tot} 次请求｜扫描 {nfiles} 个会话文件，本次重解析 {parsed} 个")
    return 0


if __name__ == "__main__":
    sys.exit(main())
