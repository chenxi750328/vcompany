#!/usr/bin/env python3
"""独立复核席 · 自带解析器（**不复用被测物 loop-detector.py 的聚合逻辑**）

目的：为盲测语料生成"我方"独立指标，用于先标注（再跑被测检测器）。
差异点（相对被测物）：
  - 工具调用与结果按 (turn, step) 配对（被测物按"同轮内第一个未配对"顺序配对）
  - 额外给出 norm_digest：抹掉数字/时间戳/十六进制/UUID/路径尾号后的摘要，
    用于对抗性探测"结果里带时间戳 ⇒ 新颖度被抬高"
  - 额外给出跨轮视图（被测物只有单轮判据）

用法：
  verify-loop-metrics.py scan [--top N]                  # 全库会话概览（标题/轮数/调用数）
  verify-loop-metrics.py metrics <sid> [--min-calls 1]   # 逐轮我方指标
  verify-loop-metrics.py turns <sid>                     # 轮级时间线（start/end/calls/text）
"""
from __future__ import annotations
import argparse
import collections
import hashlib
import json
import pathlib
import re
import subprocess
import sys

SESSIONS = pathlib.Path("/home/cx/.dsh-02/sessions/--home-cx-dptest--")


def load(sid: str) -> list[dict]:
    p = SESSIONS / sid / "session.v4.jsonl.zstd"
    if not p.is_file():
        cand = list(pathlib.Path("/home/cx/.dsh-02/sessions").rglob(f"{sid}/session.v4.jsonl.zstd"))
        if not cand:
            return []
        p = cand[0]
    raw = subprocess.run(["zstd", "-dc", str(p)], capture_output=True, timeout=600).stdout
    out = []
    for line in raw.decode("utf-8", "replace").split("\n"):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out


def dg(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:12]


_NORM = [
    (re.compile(r"\b[0-9a-fA-F]{8,}\b"), "<HEX>"),
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:?\d{2})?"), "<TS>"),
    (re.compile(r"\b\d{1,2}:\d{2}:\d{2}(\.\d+)?\b"), "<TIME>"),
    (re.compile(r"\b\d+(\.\d+)?\b"), "<N>"),
]


def ndg(text: str) -> str:
    s = text
    for rx, rep in _NORM:
        s = rx.sub(rep, s)
    return dg(s)


def args_key(raw) -> str:
    try:
        a = json.loads(raw or "{}")
    except Exception:
        a = raw or ""
    s = json.dumps(a, ensure_ascii=False, sort_keys=True) if isinstance(a, (dict, list)) else str(a)
    return " ".join(s.split())


def block_text(msg) -> str:
    if not isinstance(msg, dict):
        return ""
    return "".join(b.get("text", "") for b in (msg.get("content") or []) if isinstance(b, dict))


def per_turn(events: list[dict]) -> dict[int, dict]:
    per: dict[int, dict] = {}

    def slot(t):
        return per.setdefault(t, {"calls": [], "textLen": 0, "textTs": [], "t0": None, "t1": None,
                                  "steps": set(), "userMsgs": 0, "errors": 0})

    pend = collections.defaultdict(collections.deque)  # (turn,step) -> deque of call idx
    for e in events:
        d = e.get("data") or {}
        t = d.get("turn")
        if t is None:
            continue
        ts = e.get("time") or 0
        s = slot(t)
        s["t0"] = ts if s["t0"] is None else min(s["t0"], ts)
        s["t1"] = ts if s["t1"] is None else max(s["t1"], ts)
        if d.get("step") is not None:
            s["steps"].add(d["step"])
        et = e.get("type")
        if et == "tool/call":
            s["calls"].append({"name": d.get("name"), "args": args_key(d.get("arguments")),
                               "step": d.get("step"), "digest": None, "ndigest": None,
                               "preview": ""})
            pend[(t, d.get("step"))].append(len(s["calls"]) - 1)
        elif et == "tool/result":
            txt = block_text(d.get("message"))
            q = pend[(t, d.get("step"))]
            if q:
                idx = q.popleft()
                c = s["calls"][idx]
                c["digest"] = dg(txt)
                c["ndigest"] = ndg(txt)
                c["preview"] = txt[:160].replace("\n", "⏎")
            else:  # 结果无对应调用（跨轮/截断）也算一条"无配对结果"
                s["calls"].append({"name": "<unpaired-result>", "args": "", "step": d.get("step"),
                                   "digest": dg(txt), "ndigest": ndg(txt),
                                   "preview": txt[:160].replace("\n", "⏎")})
            if d.get("error"):
                s["errors"] += 1
        elif et == "assistant/message":
            txt = "".join(b.get("text", "") for b in ((d.get("message") or {}).get("content") or [])
                          if isinstance(b, dict) and b.get("type") == "text")
            s["textLen"] += len(txt)
            if txt:
                s["textTs"].append(ts)
        elif et == "user/message":
            s["userMsgs"] += 1
    for t, s in per.items():
        s["steps"] = len(s["steps"])
    return per


def tmetrics(m: dict) -> dict:
    calls = m["calls"]
    n = len(calls)
    digests = [c["digest"] for c in calls if c["digest"]]
    ndigests = [c["ndigest"] for c in calls if c["ndigest"]]
    distinct = len(set(digests))
    # 同动作同结果最长重复（被测物 S1 的输入）
    g = collections.defaultdict(collections.Counter)
    for c in calls:
        if c["digest"]:
            g[(c["name"], c["args"])][c["digest"]] += 1
    worst = max((max(cnt.values()) for cnt in g.values() if cnt), default=0)
    # 同动作出现次数（不看结果）
    same_action = max(collections.Counter((c["name"], c["args"]) for c in calls).values(), default=0)
    return {
        "calls": n,
        "paired": len(digests),
        "unpaired": n - len(digests),
        "textLen": m["textLen"],
        "distinct": distinct,
        "novelty": round(distinct / n, 3) if n else 0.0,
        "novelty_norm": round(len(set(ndigests)) / n, 3) if n else 0.0,
        "maxIdenticalResultRun": worst,
        "maxSameAction": same_action,
        "distinctActions": len({(c["name"], c["args"]) for c in calls}),
        "spanMin": round(((m["t1"] or 0) - (m["t0"] or 0)) / 60000.0, 2),
        "errors": m["errors"],
    }


def cmd_scan(top: int) -> int:
    rows = []
    for p in sorted(SESSIONS.glob("*/session.v4.jsonl.zstd")):
        sid = p.parent.name
        ev = load(sid)
        if not ev:
            continue
        title = ""
        for e in ev:
            if e.get("type") == "session/title":
                title = json.dumps(e.get("data"), ensure_ascii=False)[:90]
        per = per_turn(ev)
        calls = sum(len(m["calls"]) for m in per.values())
        nl = [t for t, m in per.items() if tmetrics(m)["calls"] >= 3 and tmetrics(m)["textLen"] == 0]
        rows.append({"sid": sid, "title": title, "turns": len(per), "calls": calls,
                     "zeroTextTurns": len(nl), "bytes": p.stat().st_size})
    rows.sort(key=lambda r: -(r["zeroTextTurns"] * 100 + r["calls"]))
    print(f"会话数 {len(rows)}")
    print(f"{'session':46} {'turns':>5} {'calls':>6} {'0textTurns':>10}  title")
    for r in rows[:top]:
        print(f"{r['sid']:46} {r['turns']:5} {r['calls']:6} {r['zeroTextTurns']:10}  {r['title'][:60]}")
    print("\n--- 按调用数 top20 ---")
    for r in sorted(rows, key=lambda r: -r["calls"])[:20]:
        print(f"{r['sid']:46} {r['turns']:5} {r['calls']:6} {r['zeroTextTurns']:10}  {r['title'][:60]}")
    return 0


def cmd_metrics(sid: str, min_calls: int) -> int:
    per = per_turn(load(sid))
    print(f"{'turn':>5} {'calls':>5} {'pair':>4} {'unp':>3} {'text':>6} {'dst':>4} {'nov':>5} "
          f"{'novN':>5} {'maxRep':>6} {'maxAct':>6} {'dAct':>4} {'err':>3} {'min':>6}")
    for t in sorted(per):
        mm = tmetrics(per[t])
        if mm["calls"] < min_calls:
            continue
        print(f"{t:5} {mm['calls']:5} {mm['paired']:4} {mm['unpaired']:3} {mm['textLen']:6} "
              f"{mm['distinct']:4} {mm['novelty']:5} {mm['novelty_norm']:5} "
              f"{mm['maxIdenticalResultRun']:6} {mm['maxSameAction']:6} {mm['distinctActions']:4} "
              f"{mm['errors']:3} {mm['spanMin']:6}")
    return 0


def cmd_screen(sid: str) -> int:
    """候选筛选（**只用于挑出需要人工阅读的轮**，不构成标注本身）：
    命中任一规则即进入人工阅读清单。
      R1 textLen==0 且 calls>=3            （零正文，必须人读）
      R2 novelty<=0.5 且 calls>=6          （结果新颖度低）
      R3 maxSameAction>=3                  （同一动作反复）
      R4 calls>=25                         （大规模调用）
    """
    per = per_turn(load(sid))
    n = 0
    print(f"{'turn':>5} {'calls':>5} {'text':>6} {'nov':>5} {'maxRep':>6} {'maxAct':>6} {'dAct':>4} rules")
    for t in sorted(per):
        mm = tmetrics(per[t])
        if mm["calls"] < 3:
            continue
        rules = []
        if mm["textLen"] == 0:
            rules.append("R1")
        if mm["calls"] >= 6 and mm["novelty"] <= 0.5:
            rules.append("R2")
        if mm["maxSameAction"] >= 3:
            rules.append("R3")
        if mm["calls"] >= 25:
            rules.append("R4")
        if rules:
            n += 1
            print(f"{t:5} {mm['calls']:5} {mm['textLen']:6} {mm['novelty']:5} "
                  f"{mm['maxIdenticalResultRun']:6} {mm['maxSameAction']:6} {mm['distinctActions']:4} "
                  f"{','.join(rules)}")
    print(f"# 候选轮数 {n}")
    return 0


def cmd_dump(sid: str, turns: str, limit: int) -> int:
    """打印某几轮的真实动作与结果摘要（人工阅读用；只读）"""
    per = per_turn(load(sid))
    lo, hi = 0, 10 ** 9
    if turns and "-" in turns:
        lo, hi = (int(x) for x in turns.split("-"))
    elif turns:
        lo = hi = int(turns)
    for t in sorted(per):
        if not (lo <= t <= hi):
            continue
        m = per[t]
        mm = tmetrics(m)
        print(f"\n===== 轮{t}  calls={mm['calls']} textLen={mm['textLen']} novelty={mm['novelty']} "
              f"maxRep={mm['maxIdenticalResultRun']} span={mm['spanMin']}min =====")
        for i, c in enumerate(m["calls"][:limit]):
            print(f"  [{i:3}] {c['name']} step{c['step']} args={c['args'][:220]}")
            print(f"        → {c['preview'][:200]}")
        if mm["calls"] > limit:
            print(f"  ...（省略 {mm['calls'] - limit} 条）")
    return 0


def cmd_review(sid: str, turns: str, limit: int) -> int:
    """对指定轮做紧凑人工阅读：动作去重计数 + 结果样本"""
    per = per_turn(load(sid))
    want = [int(x) for x in turns.replace(" ", "").split(",") if x]
    for t in want:
        m = per.get(t)
        if not m:
            print(f"===== 轮{t}: 无数据")
            continue
        mm = tmetrics(m)
        print(f"\n===== 轮{t}  calls={mm['calls']} text={mm['textLen']} nov={mm['novelty']} "
              f"novN={mm['novelty_norm']} maxRep={mm['maxIdenticalResultRun']} "
              f"maxAct={mm['maxSameAction']} dAct={mm['distinctActions']} span={mm['spanMin']}min")
        cnt = collections.Counter((c["name"], c["args"]) for c in m["calls"])
        for i, ((nm, ar), k) in enumerate(cnt.most_common(limit)):
            print(f"  动作x{k:<4} {nm} {ar[:150]}")
        seen = []
        for c in m["calls"]:
            if c["preview"] and c["preview"] not in seen:
                seen.append(c["preview"])
            if len(seen) >= limit:
                break
        for i, p in enumerate(seen):
            print(f"  结果样本{i}: {p[:150]}")
    return 0


def cmd_turns(sid: str) -> int:
    per = per_turn(load(sid))
    for t in sorted(per):
        mm = tmetrics(per[t])
        print(f"  轮{t:<5} calls={mm['calls']:<4} text={mm['textLen']:<6} nov={mm['novelty']:<6} "
              f"maxRep={mm['maxIdenticalResultRun']:<4} unpaired={mm['unpaired']:<3} "
              f"span={mm['spanMin']}min err={mm['errors']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["scan", "metrics", "turns", "screen", "dump", "review"])
    ap.add_argument("sid", nargs="?")
    ap.add_argument("--turns")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--min-calls", type=int, default=1)
    a = ap.parse_args()
    if a.cmd == "scan":
        return cmd_scan(a.top)
    if not a.sid:
        ap.error("需要 sid")
    if a.cmd == "metrics":
        return cmd_metrics(a.sid, a.min_calls)
    if a.cmd == "screen":
        return cmd_screen(a.sid)
    if a.cmd == "dump":
        return cmd_dump(a.sid, a.turns or "", a.limit)
    if a.cmd == "review":
        return cmd_review(a.sid, a.turns or "", a.limit)
    return cmd_turns(a.sid)


if __name__ == "__main__":
    raise SystemExit(main())
