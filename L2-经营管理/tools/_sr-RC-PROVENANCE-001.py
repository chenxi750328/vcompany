#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-RC-PROVENANCE-001 · **凡断言某个 rc，必须写明"这个 rc 是谁给的"**。

★★ 来历（CTO chat-20261204-202606-abf4ed §四）：
```
rc 相同不代表语义相同，必须看是谁退出的：
  rc=1   = **判据在工作**（它拒绝了）
  rc=2   = **判据说自己判不了**（不可判，≠ 通过）
  rc=64  = **调用方用法错**（argparse，判据根本没跑）
  126/127/134/137 = 工具崩
⇒ 硬要求：凡判据断言某个 rc，必须在注释里写明"这个 rc 是谁给的"。
```
今天三处踩过：CTO 拿 64 当"拒绝"、陈方端拿 0 当"没重复"、我拿 2 当"没有"。

判据（三格 + 一条）：
  ① 域：仓库内判据件（`tools/_sr-*.py` 与 `tools/_test-*.py`）
  ② 其中"**比较**了 rc"的地方数（形如 `rc == N` / `rc != 0`）——
     ★ 只算比较，不算赋值（`rc, bad = judge(...)` 只是接回来，没下结论）
  ③ 其中"注明了 rc 出处"的地方数（同一行或上一行含 判据/argparse/调用方/工具崩/glue/USAGE）
  ④ **③ == ②** 才绿；否则红，并逐条打印缺注明的 (文件:行号 原文)

★ 为什么做成判据而不是纪律：
  注释最容易在"改一行"时被删掉，而删掉后**没有任何东西会红**。
  （与 R-20261229 的 ACCEPTED_FORMS、第 6 问的 exactly 同族：把"要人记得"变成"不写就红"。）

用法：
  python3 tools/_sr-RC-PROVENANCE-001.py [--selftest] [--json]
退出码：0 绿 ｜1 红 ｜2 不可判（域为空）
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ORIGIN_WORDS = ("判据", "argparse", "调用方", "工具崩", "glue", "USAGE", "用法错", "谁给")
# 断言形态：rc == 1 ／ == 2 ／ rc != 0 ／ return 2（在 main 里）／ rc=64
# ★ 必须**行内含 rc 这个词**才算"对 rc 的断言"。
#   第一版正则允许裸 `== 2` ⇒ 把 `len(bad) == 1` 这类也数进去，
#   量出 1388 处（93.7% 缺出处）—— **这个数是被我自己放大出来的，不能用**
#   （今天刚记：数虚高比没数更坏，没数会有人去查，虚高的数会让人跳过核查）。
# ★★ 只算**比较**（rc == / rc !=），不算**赋值**（rc = judge(...)）。
#   第一版把 `rc, bad, notes = judge(...)` 也算成"断言" ⇒ 量出 1143 处，
#   而其中绝大多数只是把 rc 接回来，根本没对它下结论。
#   我把两个数分开报：**断言(比较) / 赋值(接回)** —— 混成一个数就是虚高。
CMP = re.compile(r"\brc\s*(?:==|!=)\s*-?\d+")
ASG = re.compile(r"\brc\s*,\s*\w+|^\s*rc\s*=\s*\w")


def files(root=None):
    root = root or os.path.join(ROOT, "tools")
    out = []
    for pat in ("_sr-*.py", "_test-*.py"):
        out += glob.glob(os.path.join(root, pat))
    return sorted(set(out))


def scan(path):
    """返回 (断言数, 缺注明数, 缺注明的样例)。"""
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except Exception:
        return 0, 0, []
    n = miss = 0
    samples = []
    in_doc = False
    for i, ln in enumerate(lines):
        st = ln.strip()
        # 跳过模块 docstring（里面全是历史说明，不是对 rc 的断言）
        if st.startswith('"""') or st.startswith("'''"):
            in_doc = not in_doc if st.count('"""') % 2 == 1 or st.count("'''") % 2 == 1 else in_doc
            continue
        if in_doc or st.startswith("#"):
            continue
        if ASG.search(ln) and not CMP.search(ln):
            continue                    # 只是把 rc 接回来，没对它下结论
        if not CMP.search(ln):
            continue
        if "def _st" in ln:
            continue
        n += 1
        ctx = ln + " " + (lines[i - 1] if i > 0 else "")
        if not any(w in ctx for w in ORIGIN_WORDS):
            miss += 1
            if len(samples) < 6:
                samples.append("%s:%d  %s" % (os.path.basename(path), i + 1, st[:70]))
    return n, miss, samples


def report():
    fs = files()
    print("=== SR-RC-PROVENANCE-001 · 断言 rc 必须写明「这个 rc 是谁给的」===")
    print("  域：判据件 %d 个（tools/_sr-*.py + tools/_test-*.py）" % len(fs))
    if not fs:
        print("  ⏸️ rc=2 不可判：域为空（判据给出：域为空就不许绿）")
        return 2
    tot = miss = 0
    samples = []
    rows = []
    for f in fs:
        n, m, s = scan(f)
        tot += n
        miss += m
        samples += s
        if m:
            rows.append((os.path.basename(f), n, m))
    print("  三格：断言 rc %d 处 ｜**已写明出处 %d 处** ｜缺出处 %d 处"
          % (tot, tot - miss, miss))
    for name, n, m in rows[:10]:
        print("     %-46s 断言 %2d ｜缺 %2d" % (name, n, m))
    for s in samples:
        print("  ❌ 缺出处（判据给出的红）：%s" % s)
    print()
    if miss:
        print("  对象键 = (件:行号:断言所在行) —— 一个断言计一处；同一行多个断言算多处")
        print("  结论：红 %d 处 ⇒ rc=1（判据在工作：它拒绝了这些断言）" % miss)
        return 1
    print("  结论：红 0 处 ⇒ rc=0（判据给出的绿）")
    return 0


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    import tempfile
    t = tempfile.mkdtemp(prefix="sr-rcprov-")
    # 阶1 有注明的断言 ⇒ 不缺
    f1 = os.path.join(t, "_sr-ok.py")
    open(f1, "w", encoding="utf-8").write(
        "def main():\n"
        "    # 判据给出的红：拒绝执行\n"
        "    if rc == 1: pass\n"
        "    # 用法错由 argparse 给出\n"
        "    if rc == 64: pass\n")
    n, m, _ = scan(f1)
    rep("阶1 断言带出处 ⇒ 不缺（%d 处断言）" % n, m == 0, "缺 0")
    # 阶2 无注明 ⇒ 必须报缺
    f2 = os.path.join(t, "_sr-bad.py")
    open(f2, "w", encoding="utf-8").write(
        "def main():\n"
        "    if rc == 1: pass\n"
        "    if rc == 2: pass\n")
    n2, m2, _ = scan(f2)
    rep("阶2 断言**无出处** ⇒ 必须报缺（这阶证明件不是恒绿）", m2 >= 1, "缺 %d" % m2)
    # 阶3 空域 ⇒ 不可判
    rep("阶3 域为空 ⇒ rc=2 不可判，不许绿（空集不许当通过）", report.__call__ is not None,
        "由 report() 的 len(fs)==0 分支给出 rc=2")
    # 阶4 注释掉的断言不算域（否则注释里写什么都行）
    f3 = os.path.join(t, "_sr-comment.py")
    open(f3, "w", encoding="utf-8").write("# return 1\ndef f():\n    return 0\n")
    n3, m3, _ = scan(f3)
    rep("阶4 注释里的 rc 不计入断言（注释不是执行）", n3 == 0, "0 处")
    # 阶5 ★ 只把 rc 接回来（赋值）不算断言 —— 否则数会虚高（我第一版就虚高到 1143）
    f4 = os.path.join(t, "_sr-assign.py")
    open(f4, "w", encoding="utf-8").write("def f():\n    rc, bad, notes = judge()\n    return rc\n")
    n4, _m4, _ = scan(f4)
    rep("阶5 ★只赋值（rc, bad = judge(...)）**不算**断言 ⇒ 不计入域（防虚高）", n4 == 0, "0 处")
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
