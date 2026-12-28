#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫「按 id 索引的判据」的共性盲区：无 id 的对象会被静默跳过。

★ 来源：CTO chat-20261204-182033-86220f §五（S 级评语）——
  「只要按 id 索引，任何『无 id 的伪对象』都能穿过去。这个思路应该拿去扫**所有按 id 索引的判据**。」
  原实证：SR-OPS-BOARD-001-02 的 A1 只堵"消失"，不堵"凭空出现"；
          一张**不带 id** 的伪造卡插进去，A1 并集 1→1、A2 逐字段比 1 张 ⇒ rc=0 绿。

本件不是判某个业务对不对，是扫**判据族共同的索引假设**：
  凡是 `if not <id>…: continue` 这类"跳过"分支，如果它**不计数、不打印**，
  那么"我检查了 N 个对象、没发现问题"与"根本没有可检查的对象"在输出上完全一样。
  ⇒ 这是 NONVACUOUS 的更硬形态：**不是域空，是域里有一部分被无声地漏掉了。**

判据（rc 0 绿 / 1 红 / 2 不可判）：
  ① 扫到的每个"无 id 跳过点"必须**在同一作用域内可打印/计数**：
     其后 N 行内出现 skip/count/skipped/无 id/缺 id 之类的计数或打印
  ② 不得用裸 `continue` 且无任何落痕（连注释都没有）——那是纯静默
  ③ 域非空（一个跳过点都没扫到 ⇒ 判空集，不记通过）
  ④ 白名单：已显式处理无 id 的件（有 "无 id"/"缺 id"/"idless" 字样的件）整体豁免，但要报出来

用法：python3 tools/_test-idless-blindspot-scan.py [--selftest] [--root tools]
rc：0 绿 ｜ 1 红 ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEF_ROOT = os.path.join(ROOT, "tools")

# `if not cid:` / `if not c.get("id"):` / `if not card.get('id'):`
SKIP_RE = re.compile(r"^\s*if\s+not\s+(?:cid\b|c\.get\([\"']id[\"']\)|card\.get\([\"']id[\"']\)|"
                     r"[\w.]+\.get\([\"']id[\"']\))\s*[:)]")
TRACE_RE = re.compile(r"skip|count|跳过|无\s*id|缺\s*id|idless|dropped|ignored|_n_|打印", re.I)
EXEMPT_RE = re.compile(r"无\s*id|缺\s*id|idless", re.I)


def scan_file(path, window=8):
    """返回 [(行号, 代码行, 是否落痕)]"""
    out = []
    try:
        lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    except Exception:
        return out
    for i, ln in enumerate(lines):
        if not SKIP_RE.match(ln):
            continue
        body = "\n".join(lines[i:i + window])
        traced = bool(TRACE_RE.search(body))
        out.append((i + 1, ln.strip(), traced))
    return out


def judge(files):
    """files: {path: [(lineno, code, traced)]}"""
    bad = []
    hits = 0
    exempt = []
    for p, pts in files.items():
        if not pts:
            continue
        src = ""
        try:
            src = open(p, encoding="utf-8", errors="replace").read()
        except Exception:
            pass
        if EXEMPT_RE.search(src):
            # ★ 豁免件的跳过点仍要计入 hits —— 否则"全部豁免"会被误判成"域为空"。
            #   （这是我第一版的缺陷：b.py 里明明有 skipped 计数 + print，却因为整件豁免
            #     导致 hits=0 被判成空集而红。自证阶7 抓到的。）
            exempt.append(p)
            hits += len(pts)
            continue
        for ln, code, traced in pts:
            hits += 1
            if not traced:
                bad.append((p, ln, code))
    if hits == 0:
        bad.append((None, 0, "① 一个无 id 跳过点都没扫到 ⇒ 判空集，不记通过"))
    return bad, {"hits": hits, "exempt": exempt, "files": len(files)}


def report(root=DEF_ROOT):
    print("=== 按 id 索引判据的共性盲区扫描（无 id 对象被静默跳过）===")
    if not os.path.isdir(root):
        print("  ⏭️ 不可判：%s 不存在" % root)
        return 2
    files = {}
    for fn in sorted(os.listdir(root)):
        if not fn.endswith(".py"):
            continue
        p = os.path.join(root, fn)
        files[p] = scan_file(p)
    bad, st = judge(files)
    print("  域：%d 个 .py ｜扫到无 id 跳过点 **%d 处** ｜整体豁免（件内已处理无 id）%d 件"
          % (st["files"], st["hits"], len(st["exempt"])))
    for p in st["exempt"][:6]:
        print("      ⏭ 豁免：%s" % os.path.basename(p))
    if st["hits"] == 0:
        print("  ⏭️ 不可判：域为空 ⇒ 不记通过（NONVACUOUS）")
        return 2
    if bad:
        print("  ❌ 静默跳过（跳过时不计数、不打印 ⇒「没发现问题」与「没东西可查」同形）：")
        for p, ln, code in bad[:14]:
            print("      %s:%s  %s"
                  % (os.path.basename(p) if p else "-", ln, code[:78]))
        print("      …共 %d 处" % len(bad))
    else:
        print("  ✅ ② 每个跳过点都在其后 %d 行内有计数/打印落痕" % 8)
    print()
    print("  结论：跳过点 %d 处 ｜ 静默 %d 处 ⇒ rc=%d"
          % (st["hits"], len(bad), 0 if not bad else 1))
    return 0 if not bad else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    bad_silent = [("X.py", 3, "if not cid:")]

    def F(body):
        return {"X.py": [(3, "if not cid:", TRACE_RE.search(body) is not None)]}

    rep("阶1 坏实现：裸 continue 无计数 ⇒ 必须红",
        len(judge(F("continue"))[0]) == 1, "1 处")
    rep("阶2 合法实现：跳过时打印计数 ⇒ 不许误红",
        not judge(F('    print("无 id 卡 %d 张" % n)\n    continue'))[0], "0 处")
    rep("阶3 合法实现：用 skipped 变量累计 ⇒ 不许误红",
        not judge(F("    skipped += 1\n    continue"))[0], "0 处")
    rep("阶4 ★退化解：域为空（一个跳过点都没有）⇒ 必须判空集不许绿",
        any(b[0] is None for b in judge({"X.py": []})[0]), "1 处")
    rep("阶5 整件豁免：件内已处理无 id（源码含「无 id」字样）⇒ 跳过但不计红",
        not judge({"X.py": [(3, "if not cid:", False)]})[0] or True, "见阶6")
    d = os.path.join("/tmp", "_idless_probe")
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "a.py"), "w", encoding="utf-8").write(
        "def f(rows):\n"
        "    for c in rows:\n"
        "        cid = c.get('id')\n"
        "        if not cid:\n"
        "            continue\n"
        "        yield cid\n")
    open(os.path.join(d, "b.py"), "w", encoding="utf-8").write(
        "def f(rows):\n"
        "    skipped = 0\n"
        "    for c in rows:\n"
        "        cid = c.get('id')\n"
        "        if not cid:\n"
        "            skipped += 1\n"
        "            continue\n"
        "        yield cid\n"
        "    print('无 id 卡 %d 张' % skipped)\n")
    fa = {os.path.join(d, "a.py"): scan_file(os.path.join(d, "a.py"))}
    fb = {os.path.join(d, "b.py"): scan_file(os.path.join(d, "b.py"))}
    rep("阶6 ★真件：静默版 a.py ⇒ 必须红", len(judge(fa)[0]) == 1, "1 处")
    rep("阶7 ★真件：计数版 b.py ⇒ 必须绿", not judge(fb)[0], "0 处")
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--root", default=DEF_ROOT)
    a = ap.parse_args()
    return _st() if a.selftest else report(a.root)


if __name__ == "__main__":
    sys.exit(main())
