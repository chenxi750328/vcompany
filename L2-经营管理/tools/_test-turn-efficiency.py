#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-turn-efficiency.py —— L1 判据必须能被证伪。

一阶「坏实现在哪」：并发度 1.0（每工具单独往返）必须判红；请求/轮 12 必须判红；同轮重复读必须判红
二阶「数对」：并发度/请求每轮/重复率按手算值
三阶「负控」：空窗口 ⇒ rc=22（未测到 ≠ 达标）；达标夹具 ⇒ rc=0（不许恒红）
"""
import importlib.util
import sys

spec = importlib.util.spec_from_file_location("te", "/home/cx/dptest/tools/turn-efficiency.py")
te = importlib.util.module_from_spec(spec)
spec.loader.exec_module(te)
ok = bad = 0


def chk(name, cond, detail):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


def row(turn, req, calls, tools=None, sid="s1"):
    return {"day": "2026-11-30", "seat": "陈小九", "clone": "DP", "sid": sid, "turn": turn,
            "req": req, "calls": calls, "hit": 100, "miss": 10, "out": 1,
            "tools": tools if tools is not None else [("Bash", "sig%d" % i) for i in range(calls)]}


# ① 并发度 1.0（每工具单独往返）+ 请求/轮 12 ⇒ 两项都红
v = te.judge([row(i, 12, 12) for i in range(3)])
chk("① 并发度 1.0 且请求/轮 12 ⇒ LOW_CONCURRENCY + REQ_PER_TURN_HIGH",
    v["rc"] == 3 and {b["code"] for b in v["bad"]} == {"LOW_CONCURRENCY", "REQ_PER_TURN_HIGH"},
    "bad=%s" % [b["code"] for b in v["bad"]])

# ② 数对：3 轮 × (8 请求, 12 工具) ⇒ 并发度 1.5、请求/轮 8.0 ⇒ rc=0（达标，不恒红）
v = te.judge([row(i, 8, 12) for i in range(3)])
chk("② 并发度 1.5 / 请求每轮 8.0 ⇒ rc=0（恰好达标）",
    v["rc"] == 0 and v["concurrency"] == 1.5 and v["req_per_turn"] == 8.0,
    "conc=%.2f req/turn=%.1f rc=%d" % (v["concurrency"], v["req_per_turn"], v["rc"]))

# ③ 并发度 2.0 ⇒ 请求/轮自动掉到 5.7（证明"靠并发达标，不靠少干活"）
v = te.judge([row(i, 6, 12) for i in range(4)])
chk("③ 工具数不变(12/轮)、并发度 2.0 ⇒ 请求/轮 6.0 达标",
    v["rc"] == 0 and v["req_per_turn"] == 6.0 and v["calls"] == 48,
    "req/turn=%.1f calls=%d" % (v["req_per_turn"], v["calls"]))

# ④ 同轮重复读：1 轮 8 调用里有 2 个同签名 ⇒ dup_rate=2/8=25% > 5% ⇒ 红
tl = [("Bash", "a"), ("Bash", "a"), ("Read", "b"), ("Read", "c"), ("Grep", "d"), ("Glob", "e"),
      ("Edit", "f"), ("Write", "g")]
v = te.judge([row(1, 8, 8, tl)])
chk("④ 同轮同工具同参数重复 1/8 ⇒ DUP_READ_HIGH(12.5%)",
    any(b["code"] == "DUP_READ_HIGH" for b in v["bad"]) and v["dup_calls"] == 1,
    "dup_rate=%.2f dup_calls=%d" % (v["dup_rate"], v["dup_calls"]))

# ⑤ 三阶负控：空窗口 ⇒ 22
v = te.judge([])
chk("⑤ 空窗口 ⇒ rc=22（未测到 ≠ 达标）", v["rc"] == 22, "rc=%d" % v["rc"])

# ⑥ 复用判据：本件不许自带第二份日志解析
import io
src = io.open("/home/cx/dptest/tools/turn-efficiency.py", encoding="utf-8").read()
chk("⑥ 无第二份扫描器（复用 usage-attrib.scan_turns）",
    ("zstd -dc" not in src) and ("session*.jsonl" not in src) and ("scan_turns" in src),
    "len=%d" % len(src))

# ⑦ 判据值必须与「总裁批的 L1」一致（防止有人偷偷把目标改宽）
chk("⑦ 目标与裁一致：请求/轮 ≤ 8.0、并发度 ≥ 1.5",
    te.TARGET_REQ_PER_TURN == 8.0 and te.TARGET_CONCURRENCY == 1.5,
    "%.1f / %.1f" % (te.TARGET_REQ_PER_TURN, te.TARGET_CONCURRENCY))

print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(1 if bad else 0)
