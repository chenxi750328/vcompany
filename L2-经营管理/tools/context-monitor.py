#!/usr/bin/env python3
"""tools/context-monitor.py — 定时采集各会话的 context 构成，供趋势监控

背景（总裁 2026-11-02）：先搞定面板和统计监控。
  context-report.py 是"看某一刻"，本工具是"持续采"，落 JSONL 供统计/告警。

用法：
  python3 tools/context-monitor.py                 # 采一轮（最近 2h 有活动的会话）
  python3 tools/context-monitor.py --window-hours 6
  python3 tools/context-monitor.py --summary       # 看最近 24h 的趋势摘要
  python3 tools/context-monitor.py --alert-tokens 600000   # 超过阈值打告警

输出：reports/context-stats.jsonl（每会话每小时最多 1 行，避免重复）
"""
import collections
import datetime
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "/home/cx/dptest"
OUT = os.path.join(BASE, "reports/context-stats.jsonl")
HOME = "/home/cx/.dsh-02/sessions"
TZ = datetime.timezone(datetime.timedelta(hours=8))


def load_report_module():
    spec = importlib.util.spec_from_file_location("ctxrep", os.path.join(BASE, "tools/context-report.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def collect(window_hours):
    rep = load_report_module()
    cut = time.time() - window_hours * 3600
    rows = []
    for f in rep.glob.glob(os.path.join(HOME, "*", "*", "session.v4.jsonl*")):
        if os.path.getmtime(f) < cut:
            continue
        sid = os.path.basename(os.path.dirname(f))
        try:
            r = rep.analyze(sid, 0)
        except Exception:
            continue
        if not r or not r["prompt_tokens"]:
            continue
        b = dict(r["buckets"])
        rows.append(
            {
                "ts": datetime.datetime.now(TZ).isoformat(timespec="seconds"),
                "session": sid,
                "file": r["file"],
                "prompt_tokens": r["prompt_tokens"],
                "tools_count": r["tools_count"],
                "tools_tokens": b.get("Tool definitions", 0),
                "system_tokens": b.get("System prompt", 0),
                "rules_tokens": b.get("Rules", 0),
                "conversation_tokens": b.get("Conversation", 0),
                "mtime": int(os.path.getmtime(f)),
            }
        )
    return rows


def append(rows):
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    seen = set()
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                seen.add((d.get("session"), d.get("mtime")))
    n = 0
    with open(OUT, "a", encoding="utf-8") as f:
        for r in rows:
            key = (r["session"], r["mtime"])
            if key in seen:
                continue
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            n += 1
    return n


def summary(hours=24):
    cut = time.time() - hours * 3600
    rows = []
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                t = datetime.datetime.fromisoformat(d["ts"]).timestamp()
                if t >= cut:
                    rows.append(d)
    if not rows:
        print(f"最近 {hours}h 无采集数据（{OUT}）")
        return
    by = collections.defaultdict(list)
    for r in rows:
        by[r["session"]].append(r)
    print(f"最近 {hours}h 采集：{len(rows)} 条 / {len(by)} 个会话\n")
    print(f"{'session':<24}{'采样':>4}{'prompt中位':>12}{'峰值':>10}{'工具%':>7}{'历史%':>7}")
    for sid, rs in sorted(by.items(), key=lambda kv: -statistics.median(x["prompt_tokens"] for x in kv[1])):
        med = int(statistics.median(x["prompt_tokens"] for x in rs))
        peak = max(x["prompt_tokens"] for x in rs)
        tool_pct = statistics.median(x["tools_tokens"] / max(x["prompt_tokens"], 1) for x in rs) * 100
        conv_pct = statistics.median(x["conversation_tokens"] / max(x["prompt_tokens"], 1) for x in rs) * 100
        print(f"{sid[:22]:<24}{len(rs):>4}{med:>12,}{peak:>10,}{tool_pct:>6.1f}%{conv_pct:>6.1f}%")
    # 趋势：最近一条 vs 最早一条
    print("\n变化（首条 → 末条）：")
    for sid, rs in by.items():
        rs.sort(key=lambda x: x["ts"])
        if len(rs) < 2:
            continue
        print(f"  {sid[:22]:<24} {rs[0]['prompt_tokens']:>9,} → {rs[-1]['prompt_tokens']:>9,}")


def alerts(threshold):
    if not os.path.exists(OUT):
        return
    latest = {}
    with open(OUT, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d["session"] not in latest or d["ts"] > latest[d["session"]]["ts"]:
                latest[d["session"]] = d
    for sid, d in latest.items():
        if d["prompt_tokens"] >= threshold:
            print(f"⚠ {sid[:24]} prompt {d['prompt_tokens']:,} ≥ {threshold:,}（历史占 {d['conversation_tokens']:,}）")


def main():
    ap = _UP()
    ap.add_argument("--window-hours", type=float, default=2)
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--summary-hours", type=float, default=24)
    ap.add_argument("--alert-tokens", type=int, default=0)
    a = ap.parse_args()
    if a.summary:
        summary(a.summary_hours)
        return 0
    rows = collect(a.window_hours)
    n = append(rows)
    print(f"采集 {len(rows)} 个会话，新写入 {n} 条 → {OUT}")
    if a.alert_tokens:
        alerts(a.alert_tokens)
    return 0


if __name__ == "__main__":
    sys.exit(main())
