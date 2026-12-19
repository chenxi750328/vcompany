#!/usr/bin/env python3
"""汇总 llm-proxy-routes.jsonl 的会话交替频率（2026-12-08 陈正秋）。

用法：
  python3 tools/llm-proxy-interleave-summary.py
  python3 tools/llm-proxy-interleave-summary.py --since 2026-12-08T16:33:11
  python3 tools/llm-proxy-interleave-summary.py --since-file /tmp/interleave-measure-start.txt
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from collections import Counter

ROUTES = os.environ.get("LLM_PROXY_ROUTES_LOG", "/home/cx/dptest/reports/llm-proxy-routes.jsonl")


def load_rows(path, since=None):
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            ts = r.get("ts") or ""
            if since and ts < since:
                continue
            if r.get("path") not in ("/v1/chat/completions", "/chat/completions",
                                     "/v1/completions", "/completions", "/completion"):
                continue
            rows.append(r)
    return rows


def sid_of(r):
    return r.get("session_id") or (r.get("session_key") or "") or "-"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--routes", default=ROUTES)
    ap.add_argument("--since", default=None)
    ap.add_argument("--since-file", default=None)
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args()
    since = args.since
    if args.since_file and os.path.isfile(args.since_file):
        since = open(args.since_file, encoding="utf-8").read().strip() or since

    if not os.path.isfile(args.routes):
        print("NO_ROUTES", args.routes, file=sys.stderr)
        return 2
    rows = load_rows(args.routes, since=since)
    with_sid = [r for r in rows if sid_of(r) not in ("", "-", "anon", "s:anon")]

    print("=== llm-proxy interleave summary ===")
    print("routes:", args.routes)
    print("since:", since or "(all)")
    print("n_requests:", len(rows), "with_session:", len(with_sid))
    if not with_sid:
        print("NO_SESSION_ROWS")
        return 1

    sids = [sid_of(r) for r in with_sid]
    uniq = sorted(set(sids))
    print("uniq_sessions:", len(uniq))

    switches = sum(1 for a, b in zip(sids, sids[1:]) if a != b)
    n_pairs = max(1, len(sids) - 1)
    switch_rate = switches / n_pairs
    print("adjacent_switches:", switches, "/", n_pairs, "= %.1f%%" % (100 * switch_rate))

    runs = []
    cur, n = sids[0], 1
    for s in sids[1:]:
        if s == cur:
            n += 1
        else:
            runs.append(n)
            cur, n = s, 1
    runs.append(n)
    print("sticky_run_len: n=%d p50=%.1f mean=%.2f max=%d"
          % (len(runs), statistics.median(runs), statistics.mean(runs), max(runs)))

    cnt = Counter(sids)
    print("top_sessions:")
    for sid, c in cnt.most_common(8):
        print("  %3d  %s" % (c, sid[:72]))

    evals = [int(r["eval_tokens"]) for r in with_sid if r.get("eval_tokens") is not None]
    prompts = [int(r["prompt_tokens"]) for r in with_sid if r.get("prompt_tokens") is not None]
    mss = [int(r["ms"]) for r in with_sid if r.get("ms") is not None]
    if evals:
        print("eval_tokens: n=%d p50=%d mean=%.1f max=%d ge10k=%d"
              % (len(evals), statistics.median(evals), statistics.mean(evals),
                 max(evals), sum(1 for x in evals if x >= 10000)))
    if prompts:
        print("prompt_tokens: n=%d p50=%d mean=%.1f"
              % (len(prompts), statistics.median(prompts), statistics.mean(prompts)))
    hit = []
    for r in with_sid:
        pt = r.get("prompt_tokens")
        ct = r.get("cached_tokens")
        if pt is None or ct is None:
            continue
        try:
            pt_i = int(pt)
            if pt_i > 0:
                hit.append(int(ct) / pt_i)
        except Exception:
            pass
    if hit:
        print("cache_hit_ratio: p50=%.3f mean=%.3f"
              % (statistics.median(hit), statistics.mean(hit)))
    if mss:
        print("wall_ms: p50=%d mean=%.0f p90=%d"
              % (statistics.median(mss), statistics.mean(mss),
                 sorted(mss)[int(0.9 * (len(mss) - 1))]))

    ts0, ts1 = with_sid[0].get("ts"), with_sid[-1].get("ts")
    print("span:", ts0, "→", ts1)

    out = {
        "since": since,
        "n_requests": len(rows),
        "with_session": len(with_sid),
        "uniq_sessions": len(uniq),
        "adjacent_switches": switches,
        "switch_rate": round(switch_rate, 4),
        "sticky_run_p50": statistics.median(runs),
        "sticky_run_mean": round(statistics.mean(runs), 3),
        "sticky_run_max": max(runs),
        "eval_ge10k": sum(1 for x in evals if x >= 10000) if evals else 0,
        "span": [ts0, ts1],
    }
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print("json_out:", args.json_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
