#!/usr/bin/env python3
"""turn 级结局统计：按"最近一次 request/header 的 provider/model"给 `turn/end` 分类。

用途（2026-11-22 VP 要求：截断率必须可复算）：
    量"本地 27B 是否结构性截断"，判据是 `turn/end.reason.kind == max-tokens` 的占比。

用法：
    python3 tools/turn-end-stats.py                     # 默认近 24 小时
    python3 tools/turn-end-stats.py --hours 48
    python3 tools/turn-end-stats.py --hours 24 --json   # 机读

注意：
  · 这是 **turn 级**统计，不是 compaction 级 —— 别拿它跟压缩成功率混用
  · 归属口径：一条 turn 的"后端"取该 turn 内最后一次 `request/header` 的
    `header.config.{provider,model}`（同一 turn 可能换过后端，取最后一次 = 决定结局的那次）
  · 只读会话日志，不改任何状态
"""
import argparse
import collections
import datetime
import glob
import json
import os
import subprocess
import sys

SESSIONS_GLOB = os.path.expanduser("~/.dsh-02/sessions/*/session-*/session.v4.jsonl.zstd")


def iter_events(path, since):
    """逐行解压读取，只返回 >= since 的事件；坏行跳过（日志优先，不为一行报废整份）。"""
    try:
        raw = subprocess.run(["zstd", "-dc", path], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=120).stdout
    except Exception:
        return
    for line in raw.splitlines():
        if b'"turn/end"' not in line and b'"request/header"' not in line:
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        if (ev.get("time") or 0) / 1000 < since:
            continue
        yield ev


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=24.0, help="时间窗（小时），默认 24")
    ap.add_argument("--json", action="store_true", help="机读输出")
    args = ap.parse_args()

    since = (datetime.datetime.now() - datetime.timedelta(hours=args.hours)).timestamp()
    by = collections.Counter()          # (provider/model, kind) -> n
    sessions_touched = 0

    for path in glob.glob(SESSIONS_GLOB):
        try:
            if os.path.getmtime(path) < since:
                continue
        except OSError:
            continue
        last_backend = None
        touched = False
        for ev in iter_events(path, since):
            ty = ev.get("type") or ""
            if ty == "request/header":
                cfg = ((ev.get("data") or {}).get("header") or {}).get("config") or {}
                prov, model = cfg.get("provider"), cfg.get("model")
                if prov and model:
                    last_backend = f"{prov}/{model}"
                continue
            if ty != "turn/end":
                continue
            kind = ((ev.get("data") or {}).get("reason") or {}).get("kind") or "?"
            by[(last_backend or "(未知后端)", kind)] += 1
            touched = True
        sessions_touched += 1 if touched else 0

    total = sum(by.values())
    mx = sum(n for (_, k), n in by.items() if k == "max-tokens")
    # 按后端聚合 max-tokens 率（回答"截断率"，而不是全表）
    per_backend = collections.defaultdict(lambda: [0, 0])   # backend -> [max_tokens, total]
    for (backend, kind), n in by.items():
        per_backend[backend][1] += n
        if kind == "max-tokens":
            per_backend[backend][0] += n

    if args.json:
        print(json.dumps({
            "hours": args.hours, "sessions": sessions_touched, "turns": total,
            "max_tokens_total": mx,
            "per_backend": {b: {"max_tokens": v[0], "turns": v[1],
                                "rate_pct": round(v[0] * 100.0 / v[1], 1) if v[1] else 0.0}
                            for b, v in per_backend.items()},
            "by_pair": {f"{b}|{k}": n for (b, k), n in by.items()},
        }, ensure_ascii=False, indent=2))
        return 0

    print(f"时间窗 {args.hours:g}h ｜ 有 turn 的会话 {sessions_touched} 个 ｜ turn 总数 {total}")
    print(f"max-tokens 结束 {mx}（{mx * 100.0 / total if total else 0:.1f}%）\n")
    print("按后端（分子 max-tokens / 分母该后端 turn 数）：")
    for backend, (n_mx, n_tot) in sorted(per_backend.items(), key=lambda kv: -kv[1][1]):
        print(f"  {backend:42} {n_mx:4d} / {n_tot:4d} = {n_mx * 100.0 / n_tot:5.1f}%")
    print("\n结局分布（后端 × kind）：")
    for (backend, kind), n in by.most_common(20):
        print(f"  {backend:42} {kind:12} {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
