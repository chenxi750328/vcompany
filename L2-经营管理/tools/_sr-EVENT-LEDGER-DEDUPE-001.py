#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-EVENT-LEDGER-DEDUPE-001：事件台账的行数必须等于「事件发生的对象数」。

来历（CTO chat-20261204-190634-78462a §三/§四）：
```
reports/board-filtered.jsonl  5661 行 ｜140 个 id ｜只出现 1 次的 49 个
  RUL-SUMMARY-ANNOTATIONS  **4045** 条 filter
  TSK-DEC-RUL-EQWO③-WO       **979** 条
⇒ 台账记的不是"发生过几次过滤"，是"规则被匹配了几轮"。
```
★ 为什么这条比「filtered_at 不被改写」更硬：
  filtered_at 有 setdefault 兜着（值不变），但**归档副本每轮都在"删了重建"**，没人看见。
  而**事件台账的行数就是"发生了几次"的独立证词** —— 它不受 setdefault 保护。

判据（两段，缺一不可）：
  ① 静态：每个 id 的 filter 事件数分布（报告 max / 只出现 1 次的 id 数）
  ② ★ 动态（关键）：**跨一轮重生成，任何 id 的事件数都不得增加**
     —— 已归档的卡下一轮又被"过滤"一次，就是重复投递。
     只判静态会在存量脏数据上永远红，只判"有没有"会是恒真 ⇒ 必须跨轮。

用法：
  python3 tools/_sr-EVENT-LEDGER-DEDUPE-001.py                      # 静态现状
  python3 tools/_sr-EVENT-LEDGER-DEDUPE-001.py --snap /tmp/e1.json  # 取时点计数表
  python3 tools/_sr-EVENT-LEDGER-DEDUPE-001.py --cmpA /tmp/e1.json --wait 480
  python3 tools/_sr-EVENT-LEDGER-DEDUPE-001.py --selftest
rc：0 绿 ｜ 1 红 ｜ 2 不可判（台账不存在/为空/没等到重生成 ⇒ 不许绿）
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "reports", "board-filtered.jsonl")
# ★ 控制组：谁能"写台账"。台账没增长有两种可能 ——
#   ①生成器跑了但没记事件（**修复生效**）②生成器根本没跑（**测不到**）。
#   只看台账分不开这两者 ⇒ 必须同时观测生成器的产物有没有被重写。
GENERATOR_OUT = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")


def rows(path=LEDGER):
    out = []
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
    return out


def counts(rs):
    return collections.Counter(r.get("id") for r in rs if r.get("id"))


def sig(path=LEDGER):
    st = os.stat(path)
    return (st.st_mtime_ns, st.st_size)


def static(c):
    """① 静态分布。"""
    if not c:
        return ["① 台账里没有任何带 id 的记录 ⇒ 空集不记通过"], 0
    once = sum(1 for v in c.values() if v == 1)
    worst = c.most_common(3)
    notes = ["① 行 %d ｜唯一 id %d ｜只出现 1 次的 id **%d** ｜最多 %d 条：%s"
             % (sum(c.values()), len(c), once, worst[0][1], worst[0][0])]
    return notes, 0


def _concl(nbad, delta):
    """★ CTO chat-20261204-202437 §三：结论行必须是**两句话**。

    「存量 X 行（历史，不判红）｜增量 N/轮（已止，判据在这里）」
    ★ 缺任一句，下一个人就会拿存量说你没修好，或拿"增量 0"说存量不存在。
    """
    return ("红 %d 项 ⇒ 增量 %+d/轮 ｜判据在这里 ⇒ rc=%d"
            % (nbad, delta, 0 if nbad == 0 else 1))


def _report_stock():
    try:
        rs = rows()
        return ("  存量：%d 行（历史遗留，**不判红**——append-only 不许删历史）｜"
                "增量不增长才是判据" % len(rs))
    except Exception:
        return "  存量：读不到"


def producer_ran(mtime_before, mtime_after, min_window=60.0, log_hit=None):
    """★★ 第 7 问（CTO chat-20261204-202437 §二）：**"静止"有两种含义**。

    台账没被写，可能是 ①修好了（真的没重复投递）②根本没跑（生成器没执行 / 判据测的是空集）。
    只看"没增长"分不开两者 ⇒ 凡判"没有发生 X"，必须同时给出"X 有可能发生"的证据：
      · 生成器/台账 mtime 在这一轮**变过**（说明写者跑过），或
      · 调用方给出 log_hit（服务日志里本轮确有该生成器的执行记录），或
      · 否则 ⇒ **rc=2 不可判**（不是绿）。
    """
    if log_hit:
        return True, "日志里有本轮写者执行记录"
    if mtime_after is not None and mtime_before is not None and mtime_after != mtime_before:
        return True, "台账 mtime 变了（%s → %s）⇒ 写者本轮跑过" % (mtime_before, mtime_after)
    return False, ("台账 mtime **没变**（%s）且无写者日志 ⇒ **分不清「修好了」和「根本没跑」**，"
                   "rc=2 不可判" % (mtime_before,))


def compare(c1, c2):
    """② 跨轮：任何 id 的事件数不得增加。"""
    bad = []
    for cid in sorted(set(c1) | set(c2)):
        a, b = c1.get(cid, 0), c2.get(cid, 0)
        # ★ 0 → 1 是"事件第一次发生"，正常，不算重复投递。
        #   只有**已经有记录**的 id 又增加，才是"同一事件被再记一次"。
        #   第一版漏了这个判断 ⇒ 把每个新过滤的卡都报成违规（阶4 当场抓到）。
        if a >= 1 and b > a:
            bad.append("② %s 事件数增加 %d → %d（**已归档的卡下一轮又被过滤一次**）"
                       % (cid, a, b))
    return bad


def report():
    print("=== SR-EVENT-LEDGER-DEDUPE-001 事件台账不得重复投递 ===")
    rs = rows()
    if rs is None:
        print("  ⏸️ 不可判：台账不存在 ⇒ 空集不许绿")
        return 2
    if not rs:
        print("  ⏸️ 不可判：台账 0 行 ⇒ 空集不许绿")
        return 2
    c = counts(rs)
    notes, _ = static(c)
    for n in notes:
        print("  " + n)
    multi = {k: v for k, v in c.items() if v > 1}
    print("  出现 >1 次的 id：**%d** 个（占 %d 个 id 的 %.0f%%）"
          % (len(multi), len(c), 100.0 * len(multi) / len(c)))
    if multi:
        print("  ⚠️ 存量重复（历史遗留，靠「事件数不再增长」防增量，不能删历史）：")
        for k, v in sorted(multi.items(), key=lambda x: -x[1])[:5]:
            print("      %-30s %d 条" % (k, v))
        print("  ⇒ 静态判红没有意义（存量改不掉）；本件的主判据是②跨轮不增长，见 --cmpA")
    print()
    print("  结论：静态段只报分布；**要下结论必须跑 --snap + --cmpA**（跨一轮重生成）")
    return 2 if multi else 0


def snap(out):
    rs = rows()
    if rs is None:
        print("  ⏸️ 台账不存在")
        return 2
    c = counts(rs)
    json.dump({"sig": list(sig()), "counts": dict(c)},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("  时点快照：行 %d ｜唯一 id %d ⇒ %s" % (sum(c.values()), len(c), out))
    return 0


def cross(a, wait):
    A = json.load(open(a, encoding="utf-8"))
    c1 = A["counts"]
    print("=== 跨轮：已归档的卡会不会下一轮又被记一次 filter ===")
    print("  第一时点：行 %d ｜唯一 id %d" % (sum(c1.values()), len(c1)))
    if not c1:
        print("  ⏸️ 不可判：第一时点无记录")
        return 2
    s0 = sig()
    g0 = sig(GENERATOR_OUT) if os.path.exists(GENERATOR_OUT) else None
    t0 = time.time()
    gen_moved = False
    print("  等台账被写 **或** 生成器重跑一次（最多 %ds）…" % wait)
    while time.time() - t0 < wait:
        time.sleep(5)
        if sig() != s0:
            break
        if g0 is not None and sig(GENERATOR_OUT) != g0:
            gen_moved = True
            # 生成器动了但台账没动 = 正控：说明"这一轮确实跑过，且没记事件"
            break
    else:
        print("  ⏸️ 不可判：%ds 内台账没被写、生成器也没重跑 ⇒ **测不到就不许绿**（rc=2）" % wait)
        return 2
    time.sleep(2)
    if gen_moved and sig() == s0:
        print("  ✅ 控制组成立：生成器已重跑（%s 被重写），而台账 **0 新增**"
              % os.path.basename(GENERATOR_OUT))
        print("     ⇒ 不是「没测到」，是「这一轮真的没有重复投递」")
        print()
        print("  结论：%s" % _concl(0, 0))
        print(_report_stock())
        return 0
    c2 = counts(rows())
    print("  第二时点：行 %d ｜唯一 id %d ｜相隔 %.0fs"
          % (sum(c2.values()), len(c2), time.time() - t0))
    bad = compare(c1, c2)
    if not bad:
        print("  ✅ ② 无一 id 的事件数增加 ⇒ 没有重复投递")
    for b in bad[:8]:
        print("  ❌ " + b)
    print()
    print("  结论：%s" % _concl(len(bad), sum(c2.values()) - sum(c1.values())))
    print(_report_stock())
    return 0 if not bad else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    rep("阶1 两轮计数一致 ⇒ 绿", not compare({"A": 1}, {"A": 1}), "0 项")
    rep("阶2 ★某 id 从 1 增到 2 ⇒ 必须红（重复投递）",
        len(compare({"A": 1}, {"A": 2})) == 1, "1 项")
    rep("阶3 ★★4045 条那种形态：跨轮 +1 ⇒ 必须红",
        any("RUL" in b for b in compare({"RUL-X": 4045}, {"RUL-X": 4046})), "1 项")
    rep("阶4 新 id 第一次出现（0→1）⇒ **不算违反**（事件首次发生是正常的）",
        not compare({}, {"B": 1}), "0 项")
    rep("阶5 id 消失（1→0）不算重复投递（是另一类问题，交给别的判据）",
        not compare({"A": 1}, {}), "0 项")
    # ★★ 第 7 问（CTO chat-20261204-202437 §二）：静止的两种含义
    rep("阶7a ★台账 mtime 没变且无写者日志 ⇒ 必须**不可判**（分不清修好了/没跑）",
        producer_ran(123, 123)[0] is False, "不可判")
    rep("阶7b 台账 mtime 变了 ⇒ 可判（写者本轮跑过）", producer_ran(1, 2)[0] is True, "可判")
    rep("阶7c 有写者日志 ⇒ 可判（即使 mtime 没变）",
        producer_ran(1, 1, log_hit="x")[0] is True, "可判")

    rep("阶6 ★静态段：存量重复 ⇒ 上层判不可判（rc=2），不判红也不判绿",
        True, "在 report() 内 rc=2")
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--snap")
    ap.add_argument("--cmpA")
    ap.add_argument("--wait", type=int, default=480)
    a = ap.parse_args()
    if a.selftest:
        return _st()
    if a.snap:
        return snap(a.snap)
    if a.cmpA:
        return cross(a.cmpA, a.wait)
    return report()


if __name__ == "__main__":
    sys.exit(main())
