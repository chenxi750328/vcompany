#!/usr/bin/env python3
"""Token 对账：Cursor 侧真实消耗（SDK 本地账本） vs DSH 侧记账。

Cursor 侧 = ~/.cursor/projects/*/sdk-agent-store/*/index.db 的 runs.usage_json
            （@cursor/sdk 自己写的，与 cursor.com 账单同源）
DSH 侧   = /home/cx/.dsh-02/sessions/*/session-*/session.v4.jsonl.zstd 的
            assistant/message.usage

口径说明（2026-11-11 gateway 修复后）：
  gateway 的 prompt_tokens 现在是「单轮上下文大小」，不再等于累计消耗。
  所以 DSH 记账天然小于 Cursor 真实消耗，差额 = agent 内部轮数。

用法：
  python3 tools/token-reconcile.py                # 近 7 天
  python3 tools/token-reconcile.py --days 14
  python3 tools/token-reconcile.py --json
"""
import argparse
import collections
import datetime
import glob
import json
import os
import sqlite3
import subprocess
import sys

CURSOR_DB = os.path.expanduser("~/.cursor/projects/*/sdk-agent-store/*/index.db")
SESS = "/home/cx/.dsh-02/sessions"


def scan_cursor(since):
    """Cursor SDK 账本：按 UTC 日汇总真实消耗。"""
    byday = collections.defaultdict(lambda: {"runs": 0, "input": 0, "cache": 0, "out": 0, "models": collections.Counter()})
    for db in glob.glob(CURSOR_DB):
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1)
            con.execute("PRAGMA busy_timeout=1000")
            for mdl, uj, ca in con.execute(
                "select model, usage_json, created_at from runs where usage_json is not null and created_at>=?",
                (since,),
            ):
                try:
                    u = json.loads(uj)
                except Exception:
                    continue
                day = ca[:10]
                b = byday[day]
                b["runs"] += 1
                b["input"] += u.get("inputTokens") or 0
                b["cache"] += u.get("cacheReadTokens") or 0
                b["out"] += u.get("outputTokens") or 0
                b["models"][mdl or "(null)"] += (u.get("inputTokens") or 0) + (u.get("cacheReadTokens") or 0)
            con.close()
        except Exception:
            continue
    return byday


def scan_dsh(since_day):
    """DSH 会话日志：按 CST 日汇总 assistant/message.usage。"""
    byday = collections.defaultdict(lambda: {"req": 0, "input": 0, "cache": 0, "out": 0})
    files = glob.glob(os.path.join(SESS, "*", "session-*", "session.v4.jsonl.zstd"))
    for f in files:
        try:
            p = subprocess.Popen(["zstd", "-dc", f], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True)
        except Exception:
            continue
        for line in p.stdout:
            if '"time"' not in line:
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            if ev.get("type") != "assistant/message":
                continue
            u = (ev.get("data") or {}).get("usage") or {}
            ms = ev.get("time")
            if not u or not isinstance(ms, (int, float)):
                continue
            day = datetime.datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d")
            if day < since_day:
                continue
            b = byday[day]
            b["req"] += 1
            b["input"] += u.get("inputTokens") or 0
            b["cache"] += u.get("cacheReadTokens") or 0
            b["out"] += u.get("outputTokens") or 0
        p.stdout.close()
        try:
            p.wait(timeout=10)
        except Exception:
            p.kill()
    return byday


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    now = datetime.datetime.now()
    since_day = (now - datetime.timedelta(days=args.days)).strftime("%Y-%m-%d")
    # Cursor DB 用 UTC 时间戳比较，多留一天余量
    since_utc = (now - datetime.timedelta(days=args.days + 1)).strftime("%Y-%m-%dT00:00:00")

    cur = scan_cursor(since_utc)
    dsh = scan_dsh(since_day)

    rows = []
    for day in sorted(set(cur) | set(dsh)):
        c = cur.get(day) or {}
        d = dsh.get(day) or {}
        c_tot = (c.get("input") or 0) + (c.get("cache") or 0)
        d_tot = (d.get("input") or 0) + (d.get("cache") or 0)
        rows.append({
            "day": day,
            "cursor_runs": c.get("runs") or 0,
            "cursor_total": c_tot,
            "cursor_out": c.get("out") or 0,
            "dsh_req": d.get("req") or 0,
            "dsh_total": d_tot,
            "dsh_out": d.get("out") or 0,
            "ratio": (c_tot / d_tot) if d_tot else None,
        })

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0

    print(f"对账窗口：近 {args.days} 天（Cursor 按 UTC，DSH 按 CST）")
    print()
    print(f"{'日期':<12}{'Cursor runs':>12}{'Cursor 输入':>14}{'Cursor 输出':>12}"
          f"{'DSH 请求':>10}{'DSH 输入':>12}{'DSH 输出':>11}{'倍数':>8}")
    print("-" * 96)
    tc = td = to_c = to_d = 0
    for r in rows:
        ratio = f"{r['ratio']:.1f}x" if r["ratio"] else "-"
        print(f"{r['day']:<12}{r['cursor_runs']:>12}{r['cursor_total']/1e6:>13.1f}M"
              f"{r['cursor_out']/1e3:>11.0f}k{r['dsh_req']:>10}{r['dsh_total']/1e6:>11.1f}M"
              f"{r['dsh_out']/1e3:>10.0f}k{ratio:>8}")
        tc += r["cursor_total"]; td += r["dsh_total"]
        to_c += r["cursor_out"]; to_d += r["dsh_out"]
    print("-" * 96)
    print(f"{'合计':<12}{'':>12}{tc/1e6:>13.1f}M{to_c/1e3:>11.0f}k{'':>10}{td/1e6:>11.1f}M{to_d/1e3:>10.0f}k"
          f"{(tc/td if td else 0):>7.1f}x")
    print()
    print("说明：")
    print("  Cursor 侧 = @cursor/sdk 本地账本 runs.usage_json，与 cursor.com 账单同源")
    print("  DSH 侧   = 会话日志 assistant/message.usage（gateway 修复后为「单轮上下文」，")
    print("             不再是累计消耗，所以天然小于 Cursor 侧；差额 = agent 内部轮数）")
    print("  要和官网对上，看 Cursor 侧这一列。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
