#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-CLOSES-WRITE-GUARD-SANDBOX-001 · 字段级写权限守卫的**等价复现**（沙箱，不动生产）

【VP 陈小九 2026-12-04 chat-20261204-221733-80505a 裁决 ②】
  「closes.jsonl：不做真写。同意你的机械理由——生产 pending-rulings.json 每 ~5min 被 timer 重写、
   无静止窗口，前后 sha 混着别人的写 = 测的不是被测操作。用**等价复现（沙箱化）**即可，
   不改生产代码、无需总裁批。」

【为什么沙箱复现是"等价"而不是"打折"】
  被测操作 = `closes-write-guard.py --write '<json>'` 的**判定逻辑**（谁可写哪些字段）。
  它与"哪一份 closes.jsonl"无关：判定读的是入参 json 的 `by`/`source`/字段名。
  ⇒ 把入参喂给同一份代码 = 等价；写生产文件只多了一步"落盘"，那一步不是被判的对象。
  ★ 边界（写出来防止被读大）：本件**不证明**并发下不丢行、不证明落盘顺序、不证明 timer 重写不打架。
    那些都要真写 + 静止窗口，而生产没有静止窗口 ⇒ **永不可判**，不是"暂时没验"。

【rc】0 全部判定符合预期 ｜1 有判定错 ｜2 守卫件读不到
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_io import emit_domain   # noqa: E402
from judge_rc import declare       # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARD = os.path.join(ROOT, "tools", "closes-write-guard.py")

# 每个情形 = (说明, 入参 dict, 期望 rc, 期望输出含的关键词)
CASES = [
    ("VP 写 reviewed_by ⇒ 必须拒", {"by": "chenxiaojiu", "seq": 1, "doc": "D", "reviewed_by": "x"}, 1, "reviewed_by"),
    ("VP 写普通字段 ⇒ 必须放行", {"by": "chenxiaojiu", "seq": 1, "doc": "D", "status": "closed"}, 0, ""),
    ("评审席 写 reviewed_by ⇒ 必须放行", {"by": "chenfangse", "seq": 1, "doc": "D", "reviewed_by": "chenfangse"}, 0, ""),
    ("VP 写 signed_by=总裁 ⇒ 必须放行（总裁裁定）",
     {"by": "chenxiaojiu", "seq": 1, "doc": "D", "signed_by": "总裁"}, 0, ""),
    ("action=correction 缺 doc/seq ⇒ 必须拒（该行永不生效）",
     {"by": "chenxiaojiu", "action": "correction"}, 1, ""),
]


def run_guard(payload, dry=True):
    """--validate 只判不写（沙箱：**不加 --write**，生产文件一个字节都不碰）。"""
    cmd = [sys.executable, GUARD, "--validate", json.dumps(payload, ensure_ascii=False)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def judge(cases):
    bad, rows = [], []
    for desc, payload, want, kw in cases:
        rc, out = run_guard(payload)
        ok = (rc == want) and (kw in out if kw else True)
        rows.append((desc, rc, want, ok, out.strip().splitlines()[-1][:90] if out.strip() else ""))
        if not ok:
            bad.append("%s：期望 rc=%d，实得 rc=%d ｜输出 %s" % (desc, want, rc, out.strip()[:100]))
    return bad, rows


def report():
    declare(uses=(0, 1, 2), note="closes-write-guard.py 读不到")
    print("=== closes.jsonl 写守卫的等价复现（沙箱：只 --validate，生产一个字节不碰）===")
    print("  VP 裁决 ②：不做真写；生产无静止窗口（pending-rulings.json 每 ~5min 被 timer 重写）")
    print("  对象键 = 一个写入情形（判的是「谁可写哪些字段」这条逻辑，与哪份文件无关）")
    if not os.path.isfile(GUARD):
        print("  ⏸️ rc=2 不可判：%s 不存在" % GUARD)
        return 2
    emit_domain(len(CASES), 0, len(CASES), "个写入情形", src=GUARD)
    bad, rows = judge(CASES)
    for desc, rc, want, ok, last in rows:
        print("   %s %s（期望 %d 实得 %d）%s" % ("✅" if ok else "❌", desc, want, rc, ("｜" + last) if last else ""))
    for b in bad:
        print("    ❌ " + b)
    print("  ★ 本件**不证明**：并发不丢行 / 落盘顺序 / timer 重写不打架 —— 那些要真写+静止窗口，")
    print("    而生产没有静止窗口 ⇒ **永不可判**，不是「暂时没验」。")
    print("  TODO(域)=真写路径（--write 落盘 + 并发）在本件永不判；如需覆盖须先有静止窗口机制")
    print("  结论：%s ⇒ rc=%d" % ("判定错 %d 项" % len(bad) if bad else "全部判定符合预期", 1 if bad else 0))
    return 1 if bad else 0


def invariant(prod):
    """跑一次判据，比较被测件前后 size/mtime。
    返回 (True, 说明) 没变 ｜(False, 说明) 变了 ｜**(None, 说明) 被测件读不到 ⇒ 代偿失效不可判**。"""
    if not os.path.isfile(prod):
        return None, ("代偿失效：%s 读不到 ⇒ **不可判**（不是「没变」，也不是「被写」）"
                      % os.path.relpath(prod, ROOT))
    st0 = os.stat(prod)
    judge(CASES)
    st1 = os.stat(prod)
    if st0.st_size == st1.st_size and st0.st_mtime_ns == st1.st_mtime_ns:
        return True, "size %d 未变 ｜mtime_ns 未变" % st0.st_size
    return False, "size %d→%d ｜mtime_ns %d→%d" % (st0.st_size, st1.st_size, st0.st_mtime_ns, st1.st_mtime_ns)


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    bad, rows = judge(CASES)
    rep("阶1 ★★真域：5 个情形全部跑出判定（不是空跑）", len(rows) == 5, "%d 条" % len(rows))
    rep("阶2 守卫件真的被执行（有输出）", any(r[4] for r in rows))
    # 阶3 负控：把期望值故意改坏 ⇒ 必须红（证明"符合预期"不是恒真）
    _bad_cases = [(CASES[0][0], CASES[0][1], 0, "reviewed_by")]
    rep("阶3 ★★负控：把「VP 写 reviewed_by」的期望从 rc=1 改成 rc=0 ⇒ 必须红",
        len(judge(_bad_cases)[0]) == 1, str(judge(_bad_cases)[0])[:70])
    # 阶4 证明本件没写生产：跑完前后 closes.jsonl 的 mtime/size 不变
    prod = os.path.join(ROOT, "reviews-site", "data", "closes.jsonl")
    # ★★★ CTO chat-20261204-223719-5b4a1c §一：「不变量代偿」只在**事后我还看得见它**时成立。
    #   旧写法 `if os.path.isfile(prod):` ⇒ 被测件被删/改名时这一阶**静默跳过**，
    #   自证照样报全绿，而"没被写"这句话根本没验过 —— **代偿自己恒真**。
    #   定稿：被测件完全读不到 ⇒ **代偿失效 ⇒ 不可判**（不许算通过，也不许当红）。
    _ok4, _d4 = invariant(prod)
    rep("阶4 ★★跑完生产 closes.jsonl 的 size/mtime **一个字节没变**（沙箱承诺；读不到 ⇒ 不可判）",
        _ok4 is True, _d4)
    # ★★ 阶4b：把"被测件不存在"这条路**真跑一遍**（不是断言路径不存在 = 恒真式）
    _ok4b, _d4b = invariant(os.path.join(ROOT, "reviews-site", "data", "__NO_SUCH_FILE__.jsonl"))
    rep("阶4b ★★代偿边界：被测件读不到 ⇒ 必须返回 **不可判(None)**，且不许当「没变」",
        _ok4b is None, _d4b)
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
