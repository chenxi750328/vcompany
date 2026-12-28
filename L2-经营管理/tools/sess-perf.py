#!/usr/bin/env python3
"""sess-perf — 会话耗时归因（DSH 0.2 的 v4 日志版）。

为什么另写一个：老的 `sess-speed.py` / `sess-timeline.py` 是针对 0.1 的
`session.jsonl.zstd` + `assistant/chunk`（流式增量）写的；0.2 的 v4 日志**不落流式
chunk**，TTFT 那种算法失效。这里改成从 `step/start→step/end`、工具调用时间戳、
压缩事件与重试事件反推，回答"这轮为什么花了几十分钟、瓶颈在哪"。

归因口径（互不重叠地逼近墙钟时间）：
    total       = 会话首末事件时间差
    model       = Σ step 时长 − 该 step 内工具占用（工具是 step 内串行发生的）
    tool        = Σ (tool/result − tool/call)（按 callId 配对）
    compaction  = Σ (compaction/end − compaction/start)
    other       = total − model − tool − compaction（等待/排队/用户思考/重试退避）

用法：
    python3 sess-perf.py --session 7a4269b3                 # 默认 0.2 home
    python3 sess-perf.py --session 7a4269b3 --root ~/.dsh    # 老 home（v0 日志，尽力而为）
    python3 sess-perf.py --session 7a4269b3 --top 12 --json
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import glob
import json
import os
import subprocess
import sys


def find_session(root: str, prefix: str) -> str | None:
    for pat in ("*/*/session*.jsonl.zstd", "*/session*.jsonl.zstd"):
        for f in sorted(glob.glob(os.path.join(os.path.expanduser(root), "sessions", pat)),
                        key=os.path.getmtime, reverse=True):
            if prefix in f:
                return f
    return None


def load(path: str) -> list[dict]:
    try:
        raw = subprocess.run(["zstd", "-dc", path], capture_output=True, timeout=300).stdout.decode("utf-8", "replace")
    except Exception:
        return []
    out = []
    for line in raw.splitlines():
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out


def ts(e: dict):
    return e.get("time") or e.get("time0")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(os.path.expanduser("~/.dsh-02")))
    ap.add_argument("--session", required=True)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    path = find_session(args.root, args.session)
    if not path:
        print("找不到会话", file=sys.stderr)
        return 2
    ev = load(path)
    if not ev:
        print("会话日志为空", file=sys.stderr)
        return 2

    times = [ts(e) for e in ev if ts(e)]
    t0, t1 = min(times), max(times)
    total = (t1 - t0) / 1000

    steps: dict[tuple, dict] = {}
    calls: dict[str, dict] = {}
    comps: dict[str, dict] = {}
    retries = 0
    turn_windows: dict = {}
    usage_by_step: dict[tuple, dict] = {}
    turns = set()
    models = collections.Counter()

    for e in ev:
        t = e.get("type") or ""
        d = e.get("data") or {}
        tm = ts(e)
        key = (d.get("turn"), d.get("step"))
        if t == "step/start":
            steps.setdefault(key, {"start": tm, "end": None, "tool": 0.0})
        elif t == "step/end":
            s = steps.setdefault(key, {"start": None, "end": None, "tool": 0.0})
            s["end"] = tm
        elif t == "tool/call":
            calls.setdefault(d.get("callId"), {"name": d.get("name"), "start": tm, "end": None, "step": key})
        elif t == "tool/result":
            cid = d.get("toolCallId") or d.get("callId") or (d.get("message") or {}).get("toolCallId")
            c = calls.setdefault(cid, {"name": None, "start": None, "end": None, "step": key})
            c["end"] = tm
        elif t == "compaction/start":
            comps.setdefault(d.get("compactionId"), {"start": tm, "end": None, "error": None, "shadowed": 0})
        elif t == "compaction/end":
            c = comps.setdefault(d.get("compactionId"), {"start": None, "end": None, "error": None, "shadowed": 0})
            c["end"] = tm
            c["error"] = d.get("error")
        elif t == "compaction/summary":
            c = comps.setdefault(d.get("compactionId"), {"start": None, "end": None, "error": None, "shadowed": 0})
            c["shadowed"] = d.get("shadowedTokenCount") or 0
            u = d.get("usage") or {}
            c["in"], c["out"] = u.get("inputTokens"), u.get("outputTokens")
        elif t == "llm/retry":
            retries += 1
        elif t == "turn/start":
            turns.add(d.get("turn"))
            turn_windows[d.get("turn")] = {"start": tm, "end": None}
        elif t == "turn/end":
            w = turn_windows.setdefault(d.get("turn"), {"start": None, "end": None})
            w["end"] = tm
        elif t == "request/header":
            cfg = (d.get("header") or {}).get("config") or {}
            if cfg.get("model"):
                models[f"{cfg.get('provider')}/{cfg.get('model')}"] += 1
        # usage：assistant/message 上，或事件顶层
        u = None
        if isinstance(d.get("usage"), dict):
            u = d["usage"]
        elif isinstance((d.get("message") or {}).get("usage"), dict):
            u = d["message"]["usage"]
        if u and u.get("inputTokens") is not None and key[0] is not None:
            usage_by_step[key] = u

    # 工具占用归属到 step
    # 护栏：会话中断/恢复时，call 与 result 可能隔着几小时（甚至跨 VM 重启）才配对，
    # 那类时长不是工具执行时间（实测 read 中位 0.0s，却有一条 18596s）→ 超过阈值即判为异常配对。
    TOOL_MAX_S = 300.0
    bad_pairs = []
    for c in calls.values():
        if c["start"] and c["end"] and c["end"] > c["start"]:
            dur = (c["end"] - c["start"]) / 1000
            if dur > TOOL_MAX_S:
                bad_pairs.append((c["name"], dur, c["step"]))
                c["dur"] = None
                continue
            c["dur"] = dur
            s = steps.get(c["step"])
            if s:
                s["tool"] += dur
        else:
            c["dur"] = None

    active_windows = [(w["start"], w["end"]) for w in turn_windows.values() if w["start"] and w["end"] and w["end"] > w["start"]]
    active_total = sum((b - a) / 1000 for a, b in active_windows)
    def in_active(x):
        return x is not None and any(a <= x <= b for a, b in active_windows)

    model_time = 0.0
    slow_steps = []
    in_tok = out_tok = 0
    for key, s in steps.items():
        if not (s["start"] and s["end"]) or s["end"] <= s["start"]:
            continue
        if not in_active(s["start"]) and not in_active(s["end"]):
            continue
        dur = (s["end"] - s["start"]) / 1000
        net = max(0.0, dur - s["tool"])
        model_time += net
        u = usage_by_step.get(key) or {}
        in_tok += u.get("inputTokens") or 0
        out_tok += u.get("outputTokens") or 0
        slow_steps.append({"turn": key[0], "step": key[1], "start": s["start"], "dur": dur,
                           "tool": s["tool"], "model": net,
                           "in": u.get("inputTokens"), "out": u.get("outputTokens")})

    tool_time = sum(c["dur"] for c in calls.values() if c["dur"] and in_active(c["start"]))
    comp_durs = [(c["start"], c["end"], (c["end"] - c["start"]) / 1000, c["error"], c["shadowed"])
                 for c in comps.values() if c["start"] and c["end"] and c["end"] > c["start"]]
    comp_time = sum(x[2] for x in comp_durs if in_active(x[0]))
    other = max(0.0, active_total - model_time - tool_time - comp_time)

    # 逐轮：活跃时长与构成
    per_turn = []
    for turn, w in sorted(turn_windows.items(), key=lambda kv: (kv[1]["start"] or 0)):
        if not (w["start"] and w["end"]) or w["end"] <= w["start"]:
            continue
        a, b = w["start"], w["end"]
        dur = (b - a) / 1000
        m = sum(r["model"] for r in slow_steps if r["turn"] == turn)
        tl = sum(c["dur"] for c in calls.values() if c["dur"] and c["step"][0] == turn)
        cp = sum(x[2] for x in comp_durs if a <= x[0] <= b)
        t_in = sum((usage_by_step.get(k) or {}).get("inputTokens") or 0 for k in usage_by_step if k[0] == turn)
        t_out = sum((usage_by_step.get(k) or {}).get("outputTokens") or 0 for k in usage_by_step if k[0] == turn)
        mx = max([(usage_by_step.get(k) or {}).get("inputTokens") or 0 for k in usage_by_step if k[0] == turn] or [0])
        per_turn.append({"turn": turn, "start": a, "dur": dur, "model": m, "tool": tl, "comp": cp,
                         "wait": max(0.0, dur - m - tl - cp), "in": t_in, "out": t_out, "max_in": mx,
                         "steps": sum(1 for r in slow_steps if r["turn"] == turn)})

    by_tool = collections.Counter()
    for c in calls.values():
        if c["dur"]:
            by_tool[c["name"] or "?"] += c["dur"]

    def mmss(sec):
        return f"{int(sec//60)}m{sec%60:04.1f}s" if sec >= 60 else f"{sec:.1f}s"

    if args.json:
        print(json.dumps({"session": os.path.basename(os.path.dirname(path)), "total_s": total,
                          "model_s": model_time, "tool_s": tool_time, "compaction_s": comp_time,
                          "other_s": other, "in_tokens": in_tok, "out_tokens": out_tok,
                          "compactions": len(comp_durs), "retries": retries,
                          "models": dict(models), "steps": len(slow_steps),
                          "top_steps": sorted(slow_steps, key=lambda r: -r["dur"])[:args.top],
                          "active_s": active_total, "per_turn": per_turn,
                          "top_tools": by_tool.most_common(args.top)}, ensure_ascii=False, indent=2))
        return 0

    print(f"会话 {os.path.basename(os.path.dirname(path))}")
    print(f"  时间跨度 {dt.datetime.fromtimestamp(t0/1000):%m-%d %H:%M:%S} → {dt.datetime.fromtimestamp(t1/1000):%H:%M:%S}"
          f"   共 {mmss(total)}")
    print(f"  轮次 {len(turns)}  步 {len(steps)}  工具调用 {len(calls)}  压缩 {len(comps)}  重试 {retries}")
    print(f"  ⚠️ 墙钟总长含跨天空闲；下面归因只在**活跃轮次窗口**内统计，活跃合计 {mmss(active_total)}"
          f"（空闲 {mmss(max(0.0, total-active_total))}）")
    print(f"  模型: {', '.join(f'{k}×{v}' for k, v in models.most_common(3))}")

    print("\n═══ 耗时归因（占墙钟比例）═══")
    for label, val in (("模型生成", model_time), ("工具执行", tool_time),
                       ("上下文压缩", comp_time), ("其它(排队/等待/重试)", other)):
        pct = 100 * val / active_total if active_total else 0
        bar = "█" * int(pct / 2.5)
        print(f"  {label:<22}{mmss(val):>10}  {pct:5.1f}%  {bar}")
    if model_time > 5 and out_tok:
        print(f"\n  模型侧吞吐: 输出 {out_tok} tok / 生成 {mmss(model_time)} ≈ {out_tok/model_time:.1f} tok/s"
              f"（输入累计 {in_tok} tok）")

    print(f"\n═══ 最慢的 {args.top} 个 step ═══")
    print(f"  {'时间':>8} {'轮/步':>8} {'总计':>8} {'其中工具':>9} {'净模型':>8} {'输入tok':>8} {'输出tok':>8}")
    for r in sorted(slow_steps, key=lambda x: -x["dur"])[:args.top]:
        tm = dt.datetime.fromtimestamp(r["start"] / 1000).strftime("%H:%M:%S")
        print(f"  {tm:>8} {str(r['turn'])+'/'+str(r['step']):>8} {mmss(r['dur']):>8} {mmss(r['tool']):>9} "
              f"{mmss(r['model']):>8} {str(r['in'] or '-'):>8} {str(r['out'] or '-'):>8}")

    print(f"\n═══ 最慢的 {args.top} 轮（活跃时长）═══")
    print(f"  {'开始':>8} {'轮':>4} {'时长':>9} {'模型':>8} {'工具':>7} {'压缩':>8} {'其它':>7} {'步':>4} {'输出tok':>8} {'最大输入':>9}")
    for r in sorted(per_turn, key=lambda x: -x["dur"])[:args.top]:
        print(f"  {dt.datetime.fromtimestamp(r['start']/1000):%H:%M:%S} {r['turn']:>4} {mmss(r['dur']):>9} "
              f"{mmss(r['model']):>8} {mmss(r['tool']):>7} {mmss(r['comp']):>8} {mmss(r['wait']):>7} "
              f"{r['steps']:>4} {r['out']:>8} {r['max_in']:>9}")

    print(f"\n═══ 工具耗时排行 ═══")
    for name, dur in by_tool.most_common(args.top):
        n = sum(1 for c in calls.values() if c["name"] == name and c["dur"])
        print(f"  {name:<18}{mmss(dur):>10}  {n:>4} 次   平均 {dur/max(1,n):.1f}s")

    if bad_pairs:
        tot = sum(d for _, d, _ in bad_pairs)
        print(f"\n⚠️ 异常配对（call→result 间隔 > {int(TOOL_MAX_S)}s，判为中断/恢复造成的假时长）: "
              f"{len(bad_pairs)} 次，合计 {tot/60:.1f} 分钟 —— 不计入工具耗时")
        for n, d, st in sorted(bad_pairs, key=lambda x: -x[1])[:3]:
            print(f"    {n} {d/3600:.1f} 小时 (turn {st[0]}/step {st[1]})")

    if comp_durs:
        print(f"\n═══ 压缩开销 ═══")
        print(f"  次数 {len(comp_durs)}  总耗时 {mmss(comp_time)}  平均 {comp_time/len(comp_durs):.1f}s"
              f"  失败 {sum(1 for x in comp_durs if x[3])}  影子 token 合计 {sum(x[4] for x in comp_durs)}")
        for st, en, dur, err, sh in sorted(comp_durs, key=lambda x: -x[2])[:5]:
            print(f"    {dt.datetime.fromtimestamp(st/1000):%H:%M:%S}  {dur:6.1f}s  影子 {sh:>6} tok  {err or ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
