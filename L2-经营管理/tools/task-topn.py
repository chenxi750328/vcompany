#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TASK 级 TOP N：按「调用次数」和「token」双排序（总裁 2026-11-26 12:52 要求）。

数据源 reports/usage/by-task.json（tools/usage-by-task.py 产出）。
用法：
  python3 tools/task-topn.py --n 10                 # 默认按调用次数排
  python3 tools/task-topn.py --n 10 --by tokens     # 按 token 排
  python3 tools/task-topn.py --n 10 --by both       # 两张表都出
"""
import argparse, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def table(rows, by, n):
    key = "calls" if by == "calls" else "tokens"
    rows = sorted([r for r in rows if r["task"] != "(未归属)"], key=lambda r: -r[key])[:n]
    L = ["### 按%s TOP%d" % ("调用次数" if by == "calls" else "token", n), "",
         "| # | TASK | AG/分身 | tokens | 调用 | 轮次 | 每轮调用 | 上下文max/中位 | 唤醒 | 失败 | 标题 |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        L.append("| %d | %s | %s/%s | %.1fM | %d | %d | %.1f | %.0fK/%.0fK | %d | %d | %s |" % (
            i, r["task"], r["ag"], r["clone"], r["tokens"] / 1e6, r["calls"], r["turns"],
            r.get("calls_per_turn", 0),
            r["ctx_max"] / 1000, r["ctx_med"] / 1000, r["wake"], r["errors"],
            (r["title"] or "")[:26]))
    return L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--by", choices=["calls", "tokens", "both"], default="both")
    a = ap.parse_args()
    d = json.load(open(os.path.join(ROOT, "reports/usage/by-task.json"), encoding="utf-8"))
    _tot = sum(x["tokens"] for x in d["rows"]) or 1
    _na = sum(x["tokens"] for x in d["rows"] if x["task"] == "(未归属)")
    print("# TASK 级 TOP%d（区间 %s ~ %s）" % (a.n, d["range"][0], d["range"][1]))
    print("> 归属口径：按轮重置（该轮 user 消息里出现 TASK 号才归属）。**未归属 %.1f%%**——归属不全，"
          "TASK 级数字只能看相对量级，不能当账。\n" % (_na / _tot * 100))
    if a.by in ("calls", "both"):
        print("\n".join(table(d["rows"], "calls", a.n)))
    if a.by in ("tokens", "both"):
        print()
        print("\n".join(table(d["rows"], "tokens", a.n)))


if __name__ == "__main__":
    main()
