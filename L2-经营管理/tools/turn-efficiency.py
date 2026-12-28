#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""turn-efficiency.py —— L1 判据：请求次数 / 轮（总裁 2026-11-30 批 L1）

## 为什么是这三个数
基线（2026-11-24~11-30）实测：请求 72,005｜工具调用 67,589｜轮 5,928
  ⇒ 请求/轮 = 12.15，工具/请求 = 0.94（**并发度 1.07**）⇒ **一次往返几乎只发一个工具调用**
所以「请求/轮 12.15」不是叙述多，而是**工具调用没并发**：
  请求/轮 ≈ 工具调用/轮 ÷ 并发度
把并发度从 1.07 提到 **1.5**，请求/轮 = 11.4/1.5 ≈ **7.6 ≤ 8（达标）**——**不用减少干活**。

## 判据（自带三阶）
  J1 并发度 = 工具调用/请求 ≥ 1.5            （坏项=每个工具单独往返）
  J2 请求/轮 ≤ 8.0                          （总裁批的 L1 目标）
  J3 同轮重复读率（同工具同参数 ≥2 次）≤ 5%   （读了又读 = 白付两次未命中）
rc：0 全绿｜3 有坏项｜22 未测到（窗口内无轮）

## 用法
  python3 tools/turn-efficiency.py --from 2026-11-24 --to 2026-11-30 [--top 8] [--json]
自证：python3 tools/_test-turn-efficiency.py
"""
import argparse
import collections
import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET_REQ_PER_TURN = 8.0
TARGET_CONCURRENCY = 1.5
MAX_DUP_RATE = 0.05


def scanner():
    spec = importlib.util.spec_from_file_location("usage_attrib", os.path.join(ROOT, "tools/usage-attrib.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def judge(rows):
    """纯函数：给定逐轮明细，出三个数与坏项。**不读文件、不猜**，便于夹具直测。"""
    turns = [r for r in rows if r.get("req")]
    if not turns:
        return {"rc": 22, "why": "窗口内没有带请求的轮（未测到 ≠ 达标）"}
    req = sum(r["req"] for r in turns)
    calls = sum(r.get("calls", 0) for r in turns)
    conc = (calls / req) if req else 0.0
    per_turn = req / len(turns)
    dup_turns = 0
    dup_calls = 0
    for r in turns:
        sigs = collections.Counter(r.get("tools") or [])
        d = sum(c - 1 for c in sigs.values() if c > 1)
        if d:
            dup_turns += 1
            dup_calls += d
    dup_rate = (dup_calls / calls) if calls else 0.0
    bad = []
    if conc < TARGET_CONCURRENCY:
        bad.append({"code": "LOW_CONCURRENCY", "got": round(conc, 3), "want": TARGET_CONCURRENCY,
                    "fix": "一次消息里并行发全部独立工具调用（不是减少调用）"})
    if per_turn > TARGET_REQ_PER_TURN:
        bad.append({"code": "REQ_PER_TURN_HIGH", "got": round(per_turn, 2), "want": TARGET_REQ_PER_TURN,
                    "fix": "先提并发度；仍超标再减少轮内调用"})
    if dup_rate > MAX_DUP_RATE:
        bad.append({"code": "DUP_READ_HIGH", "got": round(dup_rate, 4), "want": MAX_DUP_RATE,
                    "fix": "同轮已读过的件/命令复用结果，不要重读"})
    by_ag = collections.defaultdict(lambda: {"req": 0, "calls": 0, "turns": 0})
    for r in turns:
        b = by_ag["%s/%s" % (r["seat"], r["clone"])]
        b["req"] += r["req"]; b["calls"] += r.get("calls", 0); b["turns"] += 1
    ag_rows = [{"ag": k, "req": v["req"], "calls": v["calls"], "turns": v["turns"],
                "conc": round(v["calls"] / v["req"], 2) if v["req"] else 0.0,
                "req_per_turn": round(v["req"] / v["turns"], 2) if v["turns"] else 0.0}
               for k, v in by_ag.items()]
    ag_rows.sort(key=lambda x: -x["req"])
    worst = sorted(turns, key=lambda r: -r["req"])[:5]
    return {"rc": 3 if bad else 0,
            "req": req, "calls": calls, "turns": len(turns),
            "concurrency": round(conc, 3), "req_per_turn": round(per_turn, 2),
            "dup_calls": dup_calls, "dup_rate": round(dup_rate, 4), "dup_turns": dup_turns,
            "bad": bad, "by_ag": ag_rows, "worst_turns": [
                {"sid": r["sid"][-8:], "turn": r["turn"], "req": r["req"], "calls": r.get("calls", 0)}
                for r in worst]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="dfrom", required=True)
    ap.add_argument("--to", dest="dto", required=True)
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    ua = scanner()
    rows = ua.scan_turns(a.dfrom, a.dto, ua.clones())
    v = judge(rows)
    if a.json:
        print(json.dumps(v, ensure_ascii=False, indent=1))
        return v["rc"]
    if v["rc"] == 22:
        print("rc=22 未测到：%s" % v["why"])
        return 22
    # ★ 总裁 2026-11-30 16:2x：L1 要降的是**消息数（= 请求数）**，不是"每轮更紧凑"。
    #   消息数 = 轮数 × 请求/轮；轮数可控（调度层），请求/轮 由模型决定（只能软影响）。
    #   ⇒ 摘要必须同时印「轮/天」和「消息/天」，否则只盯 请求/轮 会把总量看不见。
    import datetime as _dt
    _d0 = _dt.date.fromisoformat(a.dfrom); _d1 = _dt.date.fromisoformat(a.dto)
    _days = max(1, (_d1 - _d0).days + 1)
    print("[summary] 域=%s~%s｜请求(消息数)=%d｜轮=%d｜工具调用=%d｜并发度=%.2f｜请求/轮=%.2f｜"
          "消息/天=%.0f｜轮/天=%.0f｜同轮重复调用=%d(%.2f%%)｜坏项=%d｜rc=%d"
          % (a.dfrom, a.dto, v["req"], v["turns"], v["calls"], v["concurrency"],
             v["req_per_turn"], v["req"] / _days, v["turns"] / _days,
             v["dup_calls"], v["dup_rate"] * 100, len(v["bad"]), v["rc"]))
    print("口径｜消息数=请求数=轮数×请求/轮｜**降消息数的主力是轮数（调度层可控）**；"
          "请求/轮 由模型决定（每个工具调用一次往返），只能软影响，不单列为目标")
    print("口径｜请求/轮 ≈ 工具调用/轮 ÷ 并发度｜目标 请求/轮≤%.1f 且 并发度≥%.1f（**靠并发达标，不靠少干活**）"
          % (TARGET_REQ_PER_TURN, TARGET_CONCURRENCY))
    for b in v["bad"]:
        print("  ❌ %s：%.4g（目标 %s）→ %s" % (b["code"], b["got"], b["want"], b["fix"]))
    print("按 AG（TOP %d）｜并发度 1.0 = 每个工具单独往返：" % a.top)
    for r in v["by_ag"][:a.top]:
        print("  %-26s 请求=%-6d 工具=%-6d 轮=%-4d 并发度=%.2f 请求/轮=%.2f"
              % (r["ag"][:26], r["req"], r["calls"], r["turns"], r["conc"], r["req_per_turn"]))
    print("最费的 5 轮：")
    for r in v["worst_turns"]:
        print("  sid…%s turn=%s 请求=%d 工具=%d" % (r["sid"], r["turn"], r["req"], r["calls"]))
    return v["rc"]


if __name__ == "__main__":
    raise SystemExit(main())
