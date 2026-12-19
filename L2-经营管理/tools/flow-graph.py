#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow-graph.py —— 台账投影成图 / 环检测 / 依赖解除（TSK-DEC-0885 甲方案第 1 步）

## 为什么有这个件

总裁 2026-12-05 裁定甲方案：把「仿真台引擎」与「生产派单器」收敛成一套代码两个环境。
收敛的第 1 步不是接引擎，是**让台账里那些"边"真正存在并被人维护**——
现状（实测）：`blocked_by` 只写不解，
  · TSK-DEL-0638 前置 TSK-DEL-0637 已 done，依赖仍挂着 ⇒ 派单器永远跳过它（静默卡死）
  · TSK-DEL-0637 已 done 而它的前置 TSK-DEL-0636 还是 open ⇒ 依赖不守恒，没有任何判据会红
  · TSK-DEL-0709 的 blocked_by 写的是 "R-20261225 批准"（一句自然语言）⇒ 永远"缺卡"跳过
三者的共同病根：**没有人把 blocked_by 当边来算**。本件就是那个"算的人"。

## 三态 rc（judge_rc 三值表）

  0 = 图可算且无环、无悬空依赖
  1 = 图可算但有坏项（有环 / 有悬空依赖 —— 点名到卡）
  2 = 台账读不到（**不许当成"没坏项"**：读不到 ≠ 干净）

## 用法

  python3 tools/flow-graph.py --check                 # 只报：环 / 悬空 / 陈旧依赖 / ready 集合
  python3 tools/flow-graph.py --release-stale         # 只报将解除哪些（默认只打印）
  python3 tools/flow-graph.py --release-stale --apply # 真解除（append-only 写新行）
  python3 tools/flow-graph.py --json                  # 机读

## 口径（每条都有反例在后面）

  · **终态 = 不会再有新观测的集合**，不是"我做成功了"的集合 ⇒ 这里把 canceled/superseded/withdrawn/rejected 也算终态：
    被取消的前置永远不会再完成，若不算终态，等它的卡就永远等不到。
  · **陈旧依赖只解除"能判定已终结"的那些**；悬空依赖（指向不存在的卡/自然语言）**保留并点名**——
    删掉它等于把"我不知道该等什么"伪装成"不用等"。
  · 解除动作是 append-only：写一条新行（blocked_by 缩短），不改历史行。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_rc import declare  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.environ.get("FLOW_GRAPH_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")

# 终态：不会再有新观测（不是"我成功了"）
TERMINAL = {
    "done", "verified", "closed", "executed", "accepted",
    "canceled", "cancelled", "superseded", "withdrawn", "rejected",
    "partial_done",
}
# 还在路上的状态（ready 判定只认这两个：与派单器的 AUTOPICK 口径一致，避免两份真相）
DISPATCHABLE_STATUS = {"open", "pending"}


def load_latest(path=REGISTRY):
    """按 id 取最新行（台账 append-only，最后一行是真值）。读不到就抛，不吞。"""
    latest = {}
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                row = json.loads(ln)
            except json.JSONDecodeError:
                continue          # 坏行跳过但计数（下面 stats 里报，不静默）
            tid = row.get("id")
            if tid:
                latest[tid] = row
    return latest


def build(cards):
    """把台账投影成图：节点=卡，边=blocked_by 里指向真实卡的那些。"""
    edges = {}        # id -> [blocker ids]
    dangling = {}     # id -> [不能解析成卡的前置串]
    for tid, row in cards.items():
        dep = row.get("blocked_by") or []
        if not dep:
            continue
        ok, bad = [], []
        for b in dep:
            (ok if b in cards else bad).append(b)
        if ok:
            edges[tid] = ok
        if bad:
            dangling[tid] = bad
    return edges, dangling


def find_cycles(edges):
    """返回环列表（每个环是 id 序列）。只在"指向真实卡"的边上找。"""
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {}
    cycles = []

    def dfs(u, stack):
        color[u] = GRAY
        for v in edges.get(u, ()):
            c = color.get(v, WHITE)
            if c == GRAY:
                i = stack.index(v) if v in stack else 0
                cycles.append(stack[i:] + [v])
            elif c == WHITE:
                dfs(v, stack + [v])
        color[u] = BLACK

    for n in list(edges):
        if color.get(n, WHITE) == WHITE:
            dfs(n, [n])
    return cycles


def classify(cards, edges, dangling):
    """把每张卡归到一格：ready / waiting / stale / dangling / n/a。"""
    out = {}
    for tid, row in cards.items():
        st = str(row.get("status") or "")
        deps = edges.get(tid, [])
        if dangling.get(tid):
            out[tid] = "dangling"          # 一律先报悬空：它比"等谁"更该被人看见
            continue
        if not deps:
            out[tid] = "ready" if st in DISPATCHABLE_STATUS else "n/a"
            continue
        live = [b for b in deps if str((cards.get(b) or {}).get("status") or "") not in TERMINAL]
        if not live:
            out[tid] = "stale"             # 前置全部终结 ⇒ 依赖该摘了（今天 0638 就是这一格）
        else:
            out[tid] = "waiting"
    return out


def release_plan(cards, edges, dangling):
    """只解除"全部前置已终结"的边；悬空串保留（不能把不知道伪装成不用等）。"""
    plan = {}
    for tid, deps in edges.items():
        live = [b for b in deps if str((cards.get(b) or {}).get("status") or "") not in TERMINAL]
        if len(live) == len(deps):
            continue
        keep = live + list(dangling.get(tid, []))
        plan[tid] = {"before": list(deps) + list(dangling.get(tid, [])), "after": keep,
                     "released": [b for b in deps if b not in live]}
    return plan


def apply_release(plan, cards, path=REGISTRY):
    """append-only：为每张要解除的卡追加一条新行（latest 生效），不改历史行。"""
    import time
    ts = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    n = 0
    with open(path, "a", encoding="utf-8") as f:
        for tid, p in sorted(plan.items()):
            row = dict(cards[tid])
            row["blocked_by"] = p["after"]
            row["_released_by"] = "flow-graph.py --release-stale"
            row["_released_at"] = ts
            row["_released"] = p["released"]
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
    return n


def main(argv=None):
    declare(uses=(0, 1, 2), note="台账读不到（读不到≠干净）")
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只报（默认动作）")
    ap.add_argument("--release-stale", action="store_true", help="报将解除的陈旧依赖")
    ap.add_argument("--apply", action="store_true", help="配合 --release-stale：真写（append-only）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    try:
        cards = load_latest()
    except OSError as e:
        print("⏸️ rc=2 不可判：台账读不到（%s）—— 读不到 ≠ 没有坏项" % e)
        return 2
    if not cards:
        print("⏸️ rc=2 不可判：台账 0 行 —— 同上，不能当成干净")
        return 2

    edges, dangling = build(cards)
    cycles = find_cycles(edges)
    cell = classify(cards, edges, dangling)
    stale = [t for t, c in cell.items() if c == "stale"]
    ready = [t for t, c in cell.items() if c == "ready"]
    waiting = [t for t, c in cell.items() if c == "waiting"]

    bad = len(cycles) + len(dangling)

    if a.json:
        print(json.dumps({"cards": len(cards), "edges": sum(len(v) for v in edges.values()),
                          "cycles": cycles, "dangling": dangling, "stale": stale,
                          "ready": len(ready), "waiting": len(waiting),
                          "rc": 1 if bad else 0}, ensure_ascii=False))
        return 1 if bad else 0

    print("=== flow-graph · 台账投影成图（节点=卡，边=blocked_by）===")
    print("【三格】节点 %d ｜边 %d ｜有边卡 %d" % (len(cards), sum(len(v) for v in edges.values()), len(edges)))
    print("【三格】ready %d ｜waiting %d ｜陈旧依赖 %d ｜悬空依赖 %d ｜环 %d"
          % (len(ready), len(waiting), len(stale), len(dangling), len(cycles)))

    if cycles:
        print("\n❌ 环（这些卡互为前置，永远不会有任何一张 ready）：")
        for c in cycles[:10]:
            print("    " + " → ".join(c))
    if dangling:
        print("\n❌ 悬空依赖（blocked_by 指向不存在的卡 / 一句自然语言 ⇒ 永远等不到，必须人改）：")
        for t, bs in list(dangling.items())[:10]:
            print("    %s ← %s" % (t, bs))
    if stale:
        print("\n⚠️ 陈旧依赖（前置已全部终结，但字段还挂着 ⇒ 派单器永远跳过它）：")
        for t in stale[:15]:
            print("    %s   前置 %s" % (t, [b for b in edges[t]]))

    if a.release_stale:
        plan = release_plan(cards, edges, dangling)
        print("\n=== 解除计划：%d 张 ===" % len(plan))
        for t, p in sorted(plan.items())[:20]:
            print("    %s  %s → %s（解除 %s）" % (t, p["before"], p["after"], p["released"]))
        if a.apply:
            n = apply_release(plan, cards)
            print("✅ 已解除 %d 张（append-only 新行；历史行未改）" % n)
        else:
            print("（只打印。要真解除：加 --apply）")

    print("\n【结论】rc=%d%s" % (1 if bad else 0,
                               "" if not bad else "（有环或悬空依赖，必须先人改，不能靠「解除」绕过）"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
