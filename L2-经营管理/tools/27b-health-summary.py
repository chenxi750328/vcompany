#!/usr/bin/env python3
"""27b-health-summary.py —— 27B 健康巡检的可读统计（含「无证据」单独计数）

背景（VP 2026-11-20 提出，CTO 采纳）：G5 加最小样本量保护后，
低负载时段的 OK 只等于「无证据」，不等于「吞吐健康」。
统计时必须把 g5_sample=INSUFFICIENT_SAMPLE 的行单独算，否则会把「没数据」读成「没问题」。

用法: python3 tools/27b-health-summary.py [--hours 24]
退出码: 0 总是（只做统计）；若「无证据」占比 >= 50% 且无任何 WARN，打印 NO_EVIDENCE_WINDOW 提示。
"""
import argparse, datetime, json, pathlib, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

LOG = pathlib.Path(__file__).resolve().parent.parent / "reports" / "monitor" / "27b-health.jsonl"

def main() -> int:
    ap = _UP()
    ap.add_argument("--hours", type=float, default=24)
    a = ap.parse_args()
    if not LOG.exists():
        print("27b-health-summary: 无日志", file=sys.stderr)
        return 0
    since = datetime.datetime.now().astimezone().timestamp() - a.hours * 3600
    rows = []
    for ln in LOG.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except Exception:
            continue
        ts = r.get("ts") or ""
        try:
            t = datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z").timestamp()
        except Exception:
            continue
        if t >= since:
            rows.append(r)
    if not rows:
        print(f"27b-health-summary: 近 {a.hours:g}h 无样本")
        return 0
    insuff = [r for r in rows if r.get("g5_sample") == "INSUFFICIENT_SAMPLE"]
    warn = [r for r in rows if r.get("verdict") == "WARN"]
    ok_with = [r for r in rows if r.get("verdict") == "OK" and r not in insuff]
    toks = [r["tok_per_sec"] for r in rows if r.get("tok_per_sec")]
    print(f"窗口 {a.hours:g}h｜样本 {len(rows)}｜有 tok {len(toks)}"
          + (f"｜中位 {sorted(toks)[len(toks)//2]:.2f} tok/s" if toks else ""))
    print(f"  WARN {len(warn)}（{100*len(warn)/len(rows):.1f}%）｜"
          f"OK(有证据) {len(ok_with)}｜OK(无吞吐证据) {len(insuff)}（{100*len(insuff)/len(rows):.1f}%）")
    if ok_with is not None:
        pass
    if insuff and len(insuff) >= 0.5 * len(rows) and not warn:
        print("  提示 NO_EVIDENCE_WINDOW：本窗口过半样本无有效吞吐证据——只能说「未发现问题」，"
              "不能说「池子健康」（G5 未判 = 没证据，不是通过）。")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
