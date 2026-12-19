#!/usr/bin/env python3
"""_test-self-inbox-routing.py —— 席位名 / 分身别名 / 会话 id 三分不许混桶（正控+负控）"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sp = importlib.util.spec_from_file_location("r", os.path.join(ROOT, "tools", "self-inbox-routing.py"))
m = importlib.util.module_from_spec(sp)
sp.loader.exec_module(m)
n = bad = 0


def ck(name, cond, info=""):
    global n, bad
    n += 1
    if not cond:
        bad += 1
    print("  %s %s%s" % ("✅" if cond else "❌", name, ("  ｜ " + str(info)) if info else ""))


def main():
    idx = m.alias_index()
    print("一阶 三分：席位名 ≠ 分身别名 ≠ 会话 id")
    ck("①-1 席位名 chenxiaojiu 归 seat（**不许**当分身别名）",
       m.classify({"to": "chenxiaojiu"}, idx) == ("seat", None), m.classify({"to": "chenxiaojiu"}, idx))
    ck("①-2 分身别名 陈小九-CTO 归 alias 且解析到 DP",
       m.classify({"to": "陈小九-CTO"}, idx) == ("alias", "DP"), m.classify({"to": "陈小九-CTO"}, idx))
    ck("①-3 会话 id 归 session_id",
       m.classify({"to": "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"}, idx)[0] == "session_id",
       m.classify({"to": "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"}, idx))
    print("二阶 负控：缺字段的老行按写法推断，且不许猜成某一个分身")
    # ★ 更正（2026-12-01T03:2x）：`chenzhengqi` **既是席位名也是一个 clone_id**（单分身席位）
    #   ⇒ 它可唯一解析到 1 个分身，所以按 alias 处理是对的；我原来断言成 seat 是**测试写错了**。
    #   真正的 seat 例必须用**一名指多分身**的席位名：`chenxiaojiu` → main/QWFN/DP/QWFN2。
    ck("②-1 老行（无 target_kind）单分身席位 chenzhengqi ⇒ alias（可唯一定位就该归属）",
       m.classify({"to": "chenzhengqi"}, idx) == ("alias", "chenzhengqi"), m.classify({"to": "chenzhengqi"}, idx))
    ck("②-1b 多分身席位 chenxiaojiu ⇒ seat（一名指 4 分身，绝不可自动归属）",
       m.classify({"to": "chenxiaojiu"}, idx) == ("seat", None), m.classify({"to": "chenxiaojiu"}, idx))
    ck("②-2 不存在的名字 ⇒ seat（**不是** alias，也不解析成任何人）",
       m.classify({"to": "查无此席"}, idx) == ("seat", None), m.classify({"to": "查无此席"}, idx))
    print("三阶 归属：席位行默认不进任何分身")
    rows = m.load_rows()
    seat_n = sum(1 for r in rows if m.classify(r, idx)[0] == "seat")
    dp_n = sum(1 for r in rows if m.classify(r, idx)[1] == "DP")
    ck("③-1 席位行数 > 0（说明确实存在未归属行，不是空集）", seat_n > 0, seat_n)
    ck("③-2 DP 可归属行数 = alias+session（不含席位行）", dp_n == 31, dp_n)
    print("\n判据：%s %d ❌ %d" % ("✅" if bad == 0 else "❌", n - bad, bad))
    return 0 if bad == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
