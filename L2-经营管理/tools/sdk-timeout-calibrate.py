#!/usr/bin/env python3
"""Derive REQUEST_TIMEOUT_MS for the SDK gateway from measured run jitter.

Reads the systemd journal of cursor-sdk.service (pino JSON lines) and computes,
for POST /v1/chat/completions that returned 200:
  mean, sd, mean+6*sd, median, p99, p99.9, max
Recommended timeout = ceil(max(mean+6sd, p99.9)) rounded up to the nearest 10s.

Usage:
  tools/sdk-timeout-calibrate.py [--journal PATH] [--since YYYY-MM-DD]
"""
import argparse
import json
import math
import statistics
import subprocess
from datetime import datetime


def load_lines(journal_path: str) -> list[dict]:
    out = []
    with open(journal_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def durations(events: list[dict]) -> list[int]:
    v = []
    for j in events:
        req = j.get("req") or {}
        res = j.get("res") or {}
        if req.get("method") == "POST" and req.get("url") == "/v1/chat/completions" and res.get("statusCode") == 200:
            rt = j.get("responseTime")
            if rt is not None:
                v.append(int(rt))
    return v


def pct(sorted_v: list[int], q: float) -> int:
    return sorted_v[min(int(len(sorted_v) * q), len(sorted_v) - 1)]


def report(name: str, v: list[int]) -> int:
    if len(v) < 2:
        print(f"{name}: n={len(v)} (too few samples)")
        return 0
    v = sorted(v)
    mean = statistics.mean(v)
    sd = statistics.stdev(v)
    six = mean + 6 * sd
    p999 = pct(v, 0.999)
    rec = int(math.ceil(max(six, p999) / 10000) * 10000)
    print(f"{name}: n={len(v)} mean={mean:.0f} sd={sd:.0f} mean+6sd={six:.0f} "
          f"median={statistics.median(v):.0f} p99={pct(v,0.99)} p99.9={p999} max={max(v)} "
          f"-> recommended REQUEST_TIMEOUT_MS={rec}")
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--journal", default="/tmp/sdk-journal.txt")
    ap.add_argument("--since", help="ISO date, filter by event time (local)")
    ap.add_argument("--dump", action="store_true", help="write raw journal to --journal first")
    args = ap.parse_args()

    if args.dump:
        subprocess.run(
            ["journalctl", "--user", "-u", "cursor-sdk.service", "--no-pager", "-o", "cat"],
            stdout=open(args.journal, "w", encoding="utf-8"), check=True,
        )

    events = load_lines(args.journal)
    since = datetime.strptime(args.since, "%Y-%m-%d").timestamp() if args.since else None
    if since:
        events = [e for e in events if e.get("time", 0) / 1000 >= since]

    all_v = durations(events)
    report("whole window", all_v)

    by_day: dict[str, list[int]] = {}
    for j in events:
        req = j.get("req") or {}
        res = j.get("res") or {}
        if req.get("method") == "POST" and req.get("url") == "/v1/chat/completions" and res.get("statusCode") == 200:
            rt = j.get("responseTime")
            if rt is None:
                continue
            day = datetime.fromtimestamp(j["time"] / 1000).strftime("%Y-%m-%d")
            by_day.setdefault(day, []).append(rt)
    for day in sorted(by_day):
        report(f"  {day}", by_day[day])


if __name__ == "__main__":
    main()
