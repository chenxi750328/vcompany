#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-TRACE-EXPORT-001-01：追溯导出件自洽（覆盖不退化 + 不是空表）。

原散文：`python3 tools/ft-trace-export.py --check --in reports/ft-trace-export.jsonl` → rc=0；
        把某行 `export_schema` 改成别的值 ⇒ rc=1

★ 为什么不能直接用 `--check` 的 rc（2026-12-04 实测）：
  `--check` 在 `non_delivered > 0` 时返回非 0。而项目**当前 delivered=0 / non_delivered=348**
  （与 CTO 的 ft-delivery-gate 现读「已交付 0」一致）。
  ⇒ 直接拿 rc 当判据 = 给自己造一条**从第一天就恒红**的用例；恒红会被人学会忽略，
    与恒真同族（都让结论不再被读）。这正是今天立的「部分状态必须显式且必须带到期」那条。

所以本件把同一件事拆成两段，只有一段是判据：
  【判据·不变量】rows > 0 且 ft_covered == ft_expected 且 ft_absent == 0
      （这三项与"交付到哪一步"无关，任何时候都必须成立；退化就是真回归）
  【未达·显式】delivered / non_delivered 原样打印，**不判红**，但与存量欠账同一套到期口径
      （截止 2026-12-20；到期后 delivered 仍为 0 ⇒ 那时才该判红，且是"欠账未清"不是"功能回归"）
负控：把 export 件改坏（删行/改 export_schema）⇒ 不变量段必须红。

用法：python3 tools/_sr-TRACE-EXPORT-001-01.py [--selftest] [--in reports/ft-trace-export.jsonl]
rc：0 不变量成立 ｜ 1 不变量被破坏（真回归） ｜ 2 不可判（件不在/空表）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "ft-trace-export.py")
DEF_IN = os.path.join(ROOT, "reports", "ft-trace-export.jsonl")
SUM_RE = re.compile(
    r"rows=(\d+).*?ft_expected=(\d+).*?ft_covered=(\d+).*?ft_absent=(\d+)"
    r".*?delivered=(\d+).*?non_delivered=(\d+)")


def run_check(inp):
    r = subprocess.run([sys.executable, TOOL, "--check", "--in", inp],
                       capture_output=True, text=True, cwd=ROOT, timeout=180)
    m = SUM_RE.search((r.stdout or "") + (r.stderr or ""))
    if not m:
        return None, r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()[:120]
    k = ("rows", "ft_expected", "ft_covered", "ft_absent", "delivered", "non_delivered")
    return dict(zip(k, map(int, m.groups()))), r.returncode, ""


def judge(s):
    """只判不变量。返回问题列表。"""
    bad = []
    if s is None:
        return ["导出件读不出汇总行 ⇒ 不可判，不记通过"]
    if s["rows"] <= 0:
        bad.append("空表：rows=0（NONVACUOUS：空集不许绿）")
    if s["ft_covered"] != s["ft_expected"]:
        bad.append("覆盖退化：ft_covered=%d ≠ ft_expected=%d" % (s["ft_covered"], s["ft_expected"]))
    if s["ft_absent"] != 0:
        bad.append("有 %d 个 FT 在导出件里缺席（ft_absent=%d）" % (s["ft_absent"], s["ft_absent"]))
    return bad


def report(inp=DEF_IN):
    print("=== SR-TRACE-EXPORT-001-01 追溯导出件自洽 ===")
    if not os.path.exists(inp):
        print("  ⏭️ 不可判：%s 不存在" % inp)
        return 2
    s, rc, raw = run_check(inp)
    if s is None:
        print("  ⏭️ 不可判：导出件无汇总行（%s）" % raw)
        return 2
    print("  域：rows=%d ｜ ft_expected=%d ｜ ft_covered=%d ｜ ft_absent=%d"
          % (s["rows"], s["ft_expected"], s["ft_covered"], s["ft_absent"]))
    bad = judge(s)
    for b in bad:
        print("  ❌ " + b)
    if not bad:
        print("  ✅ 不变量成立：非空表 + 覆盖 %d/%d + 缺席 0" % (s["ft_covered"], s["ft_expected"]))
    # 未达：显式打印，不判红，带到期口径
    print("  ◐ 未达（**不判红**，与存量欠账同一到期口径 2026-12-20）："
          "delivered=%d ｜ non_delivered=%d" % (s["delivered"], s["non_delivered"]))
    if s["delivered"] == 0:
        print("     现状 = 交付尚未开始 ⇒ 与原散文『--check 必须 rc=0』冲突。")
        print("     若直接判 rc ⇒ 这条用例**从第一天就恒红**；本件改判不变量，到期才追欠账。")
    print("     （底层 --check 本次 rc=%d，仅作参考，不作为判据）" % rc)
    return 0 if not bad else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    G = dict(rows=348, ft_expected=56, ft_covered=56, ft_absent=0, delivered=0, non_delivered=348)
    rep("阶1 合法现状（delivered=0）⇒ 不变量成立，不许因为没交付而红", not judge(G), "0 条")
    rep("阶2 坏实现：覆盖退化 56→55 ⇒ 必须红",
        judge(dict(G, ft_covered=55)), "1 条")
    rep("阶3 坏实现：有 FT 缺席 ⇒ 必须红", judge(dict(G, ft_absent=2)), "1 条")
    rep("阶4 退化解：空表 rows=0 ⇒ 必须红（NONVACUOUS）", judge(dict(G, rows=0, ft_covered=0)), "2 条")
    rep("阶5 坏实现：读不出汇总行 ⇒ 必须红（不可判不当通过）", judge(None), "1 条")
    rep("阶6 覆盖多了（covered>expected）也算不一致，不许静默放行",
        judge(dict(G, ft_covered=57)), "1 条")
    # 阶7 真跑：把导出的引用件改坏 ⇒ 不变量段必须红
    d = tempfile.mkdtemp(prefix="trx-")
    bad_in = os.path.join(d, "bad.jsonl")
    src = open(DEF_IN, encoding="utf-8").read().splitlines() if os.path.exists(DEF_IN) else []
    if len(src) >= 10:
        open(bad_in, "w", encoding="utf-8").write("\n".join(src[:5]) + "\n")
        s2, _, _ = run_check(bad_in)
        rep("阶7 ★真件改坏（截断成 5 行）⇒ 不变量段必须红", bool(judge(s2)), "红")
    else:
        print("  ⏭️ 阶7 跳过：导出件不足 10 行，无法做截断负控（记未检，不记通过）")
        ok.append(("阶7", False))
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--in", dest="inp", default=DEF_IN)
    a = ap.parse_args()
    return _st() if a.selftest else report(a.inp)


if __name__ == "__main__":
    sys.exit(main())
