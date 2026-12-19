#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""markdown 表格解析：`\\|` 转义竖线不许被当成分隔符，列数不符必须报错不许静默截断。

★ TODO(域)（CTO chat-20261204-204519 第四点，**现在写进件里，不等下一轮**）：
  默认应扫 `docs/ipd/TR2/*.md`，当前**写死**单一目标件。
  理由（CTO 原话）：「写死一个文件 = 域被钉死在"我知道的那个文件"上，而这个病毒恰好跨两件」。
  ⇒ 本件输出打一行 `DOMAIN_ON_FILE_1_OF_N=<n>`，让"域被钉死"这件事**可见**。

★ 来源（2026-12-04，我自己踩的）：tools/ft-trace-export.py:114 `line.strip("|").split("|")`
  不认 `\\|` 转义，于是这一行（源文档 :129，原文**完整**，215 字符）被切成 6 段（应为 4 段）：
    `journalctl --user -u dsh-02-web.service --since -30min \\| grep -cE 'core dumped|status=134'`
  落进回归集的 acceptance 只剩 **57 字符**，末尾一个孤立反斜杠。
  我的 precheck 读到这 57 字符判「原文断句」——**判定正确，但输入在到我手上之前就变形了**。
  ⇒ 这是四问问3（判据的输入是谁给的）的活样本，也是「看不见 ≠ 不存在」今天第三次出现。

判据（rc 0 绿 / 1 红 / 2 不可判）：
  ① 按裸 `|` 切出来的段数必须等于表头列数；不等 ⇒ 红（说明有 `\\|` 被当作分隔符）
  ② 一个 `\\|` 都没有的表也要判（域非空，NONVACUOUS）
  ③ 切完后任一单元格**以孤立反斜杠结尾** ⇒ 红（残句特征，独立于 ① 的第二道网）
  ④ 用 re.split(r'(?<!\\\\)\\|') 正确切分后，段数必须等于表头列数（证明修法有效）

用法：python3 tools/_test-md-table-escape.py [--selftest] [--file <md>]
rc：0 绿 ｜ 1 红 ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEF = os.path.join(ROOT, "docs", "ipd", "TR2", "OR-FT-SR分解_基础设施_调度_闭环_V1_陈方端_20261130.md")
SAFE_SPLIT = re.compile(r"(?<!\\)\|")
ROW_RE = re.compile(r"^\|")


def naive_split(line):
    return line.strip("|").split("|")


def safe_split(line):
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return SAFE_SPLIT.split(body)


def analyse(text):
    """返回 (问题列表, 统计)

    ★ 一份文档里有多张表且列数不同 ⇒ **遇到非表格行必须重置表头**。
      第一版没有重置，于是第一张表之后所有行都按第一张表的列数比，报出 139 项假红。
      （自证阶8 抓到：两表列数不同不许互相判红。）
    """
    lines = text.splitlines()
    header = None
    ncol = None
    bad = []
    rows = 0
    escaped = 0
    tables = []          # [(起始行, 表头列数, 表内行数)]
    cause = []           # 偏多/偏少分开记
    for i, ln in enumerate(lines, 1):
        s = ln.strip()
        if not ROW_RE.match(s):
            header, ncol = None, None      # ← 表格中断 ⇒ 下一张表重新取表头
            continue
        # ★ 2026-12-04 **回滚**（我自己刚改错，自证从 9/9 掉到 6/9）：
        #   ①②③ 模拟的是**旧实现**(naive) 的行为，表头也必须 naive 取；
        #   改成 safe 取 ⇒ 阶1b/阶2/阶3 的空触发证明全部失效。
        #   **修法只许出现在 ④**，不许污染"坏实现"那几阶。
        cells = naive_split(s)
        if ncol is None:
            # 首个表格行当表头；跳过分隔行 |---|---|
            if all(re.fullmatch(r":?-{2,}:?", c.strip()) for c in cells if c.strip()):
                continue
            header, ncol = s, len(cells)
            continue
        if all(re.fullmatch(r":?-{2,}:?", c.strip()) for c in cells if c.strip()):
            continue
        rows += 1
        if "\\|" in s:
            escaped += 1
        if len(cells) != ncol:
            bad.append("① 行%d 切出 %d 段 ≠ 表头 %d 列 ⇒ 有 `\\|` 被当成分隔符"
                       % (i, len(cells), ncol))
        for j, c in enumerate(cells):
            if c.rstrip().endswith("\\") and not c.rstrip().endswith("\\\\"):
                bad.append("③ 行%d 第%d段以孤立反斜杠结尾（残句）：%r" % (i, j + 1, c.strip()[:50]))
    if rows == 0:
        bad.append("② 域为空：表格里 0 个数据行 ⇒ 空集不记通过（NONVACUOUS）")
    # ④ 修法有效性：安全切分后列数必须对齐
    mism = 0
    _n = None
    for ln_no, ln in enumerate(lines, 1):
        s = ln.strip()
        if not ROW_RE.match(s):
            _n = None
            continue
        _c = safe_split(s) if "\\|" in s else naive_split(s)
        if all(re.fullmatch(r":?-{2,}:?", x.strip()) for x in _c if x.strip()):
            continue                      # 分隔行 |---|---| 既不是表头也不计行
        if _n is None:
            _n = len(_c)
            tables.append([ln_no, _n, 0])   # 本表第一行 = 本表自己的规格
            continue
        tables[-1][2] += 1
        got = len(safe_split(s))
        if got != _n:
            mism += 1
            # ★ 2026-12-04 加：段数**偏多**与**偏少**是两种不同的病，处置也不同。
            #   偏多 ⇒ 有 `|` 没转义（表格会被劈开，渲染就坏）
            #   偏少 ⇒ **缺分隔符/缺尾部 |**（少一列，渲染成一个长单元格）
            #   原来两种都报「有 \| 被当成分隔符」⇒ 对偏少那行是**指错方向**，
            #   人去查转义永远查不出来。这与 A4b 那次「消失 vs 内容被改」同族。
            if got > _n:
                cause.append("④ 行%d 段数 **%d > %d（偏多）** ⇒ 有 `|` 未转义，表格会被劈开"
                             % (ln_no, got, _n))
            else:
                cause.append("④ 行%d 段数 **%d < %d（偏少）** ⇒ **缺分隔符/缺行尾 `|`**，"
                             "不是转义问题，别去查 `\\|`（实测该行未转义 | 只有 %d 个，全在行首）"
                             % (ln_no, got, _n, s.count("|") - s.count("\\|")))
    if mism:
        bad.extend(cause)
        bad.append("④ 用正确切分仍有 %d 行列数不符（已按偏多/偏少分开，处置不同）" % mism)
    # ★ CTO 要求的三格：每张表打印 (起始行, 表头列数, 表内行数)
    #   理由：假红（139 项那种）一眼就能看出是"5 张表串了"
    print("  逐表三格（起始行 / 表头列数 / 表内行数）：")
    for st, nc, cnt in tables:
        print("    表@L%-5d hdr_cols=%-3d rows=%d" % (st, nc, cnt))
    return bad, {"rows": rows, "ncol": ncol, "escaped": escaped}


VIEW_LEGACY = "旧实现视角（ft-trace-export.py:114 naive 切分：line.strip('|').split('|')）"
VIEW_FIXED = "修法视角（re.split(r'(?<!\\\\)\\|')，与 markdown 语义一致）"


def report(path=DEF):
    print("=== markdown 表格 `\\|` 转义解析检查 ===")
    # ★★★ 2026-12-04（CTO chat-20261204-193115-7d707d 之后）：**两个视角必须分开报**。
    #   ①②③ 是「旧解析器会不会把这行切坏」——答的是**解析器**的问题；
    #   ④ 是「按 markdown 语义切完还对不对」——答的是**文档**的问题。
    #   同一份文件在这两个视角下结论可以不同，而且**两个都对**：
    #     行306：safe 切 4 段（渲染正常），naive 切 5 段（旧解析器会切坏）⇒ 文档没问题，解析器修过就好
    #     行428：两种切法都 2 段（缺行尾 |）⇒ **文档真缺陷**，与解析器无关
    #   以前两个视角混在一张清单里，导致 CTO 复算得 0 我算得 15，**双方都对却对不上**。
    print("  视角 A · " + VIEW_LEGACY)
    print("  视角 B · " + VIEW_FIXED)
    if not os.path.exists(path):
        print("  ⏭️ 不可判：%s 不存在" % path)
        return 2
    text = open(path, encoding="utf-8").read()
    bad, st = analyse(text)
    # ★ 让"域被钉死在一个文件上"这件事可见（CTO chat-20261204-204519 第四点）
    import glob as _g
    _n = len(_g.glob(os.path.join(os.path.dirname(path) or ".", "*.md")))
    print("  DOMAIN_ON_FILE_1_OF_N=%d ⇒ **本件只判了 1 个件，同目录还有 %d 个未判**"
          "（TODO(域)：默认应扫 docs/ipd/TR2/*.md）" % (_n, max(0, _n - 1)))
    print("  域：%s ｜数据行 %d ｜表头 %s 列 ｜含 `\\|` 的行 %d"
          % (os.path.basename(path), st["rows"], st["ncol"], st["escaped"]))
    for b in bad[:12]:
        print("  ❌ " + b)
    if len(bad) > 12:
        print("      …共 %d 项" % len(bad))
    if not bad:
        print("  ✅ ① 全部行列数对齐")
        print("  ✅ ③ 无残句单元格")
        print("  ✅ ④ 安全切分后仍对齐")
    print()
    print("  结论：行 %d ｜ 红 %d 项 ⇒ rc=%d" % (st["rows"], len(bad), 0 if not bad else 1))
    return 0 if not bad else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    def T(*lines):
        return "\n".join(lines)

    good = T("| A | B | C |", "|---|---|---|",
             "| s1 | f1 | `grep -c 'core dumped|status=134'` |")
    # ★ 阶1 原夹具写错：我本想造"合法"，却造出 `a \| b`——那正是会被裸 | 切开的形态，
    #   所以它本来就该红。自证抓到我自己的夹具描述与意图不符（夹具三问第①问）。
    #   真正的合法形态 = 整张表**一个 \| 都没有**。
    rep("阶1 合法：整表无 `\\|` ⇒ 不许误红",
        not [b for b in analyse(T("| A | B | C |", "|---|---|---|",
             "| s1 | f1 | plain |"))[0] if b.startswith(("①", "③"))], "0 项")
    rep("阶1b ★夹具自证：`a \\| b` 这种写法**本就会**被裸 | 切开 ⇒ 必须红（否则阶1 是空触发）",
        any(b.startswith("①") for b in analyse(T("| A | B | C |", "|---|---|---|",
            "| s1 | f1 | `a \\| b` |"))[0]), "1 项")
    bad1 = T("| A | B | C | D |", "|---|---|---|---|",
             "| s1 | f1 | desc | `cmd \\| grep x`；`grep y` |")
    rep("阶2 ★坏实现：`\\|` 被按裸 | 切 ⇒ 段数 6 ≠ 4，必须红",
        any(b.startswith("①") for b in analyse(bad1)[0]), "1 项")
    rep("阶3 ★残句：切完某段以孤立反斜杠结尾 ⇒ 必须红",
        any(b.startswith("③") for b in analyse(bad1)[0]), "1 项")
    rep("阶4 ★退化解：表格 0 数据行 ⇒ 必须判空集不许绿",
        any(b.startswith("②") for b in analyse(T("| A | B |"))[0]), "1 项")
    rep("阶5 正确切分：safe_split 对该行给 4 段",
        len(safe_split("| s1 | f1 | desc | `cmd \\| grep x`；`grep y` |")) == 4,
        str(len(safe_split("| s1 | f1 | desc | `cmd \\| grep x`；`grep y` |"))))
    rep("阶6 正确切分不许把转义竖线当分隔（否则阶5 会变 5 段）",
        "\\|" in " ".join(safe_split("| a | b | c \\| d |")), "保留原样")
    two = T("| A | B | C |", "|---|---|---|", "| s1 | f1 | x |",
            "", "| P | Q |", "|---|---|", "| s2 | f2 |")
    rep("阶8 ★多表：两表列数不同（3 列 / 2 列）⇒ 不许互相判红（第一版没重置表头，报出 139 项假红）",
        not [b for b in analyse(two)[0] if b.startswith("①")], "0 项")
    if os.path.exists(DEF):
        b, s = analyse(open(DEF, encoding="utf-8").read())
        rep("阶7 生产现读：该文件必须仍红（证明判据对真件有效，不是只在夹具上红）",
            bool(b), "红 %d 项" % len(b))
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--file", default=DEF)
    a = ap.parse_args()
    return _st() if a.selftest else report(a.file)


if __name__ == "__main__":
    sys.exit(main())
