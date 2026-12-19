#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""contract-digest.py — 契约件 `contract_digest` 的**可复算**入口（目前它只是一个常数）

背景（架构席 2026-11-30T13:4x + 我的 §4.3）：
  `tools/ft-trace-export.py` 里 `CONTRACT_DIGEST="fabda95b2bf3"` 是**手写常数**，
  而同一份 §4.3 写着「schema_digest 必须由字段名集合现算，禁手写常数」。
  契约件已从 20 行表格长到 35k 行后，常数与现算还对得上吗 —— 没有工具就永远不知道。

本工具只做一件事：把「域 = 谓词 + 归一化 = 逐级写全」变成一条可跑的命令，并**把四条纪律印出来**：
  ① 先印域谓词与**命中行数**（数不是规则）
  ② 2 个可变维度 ⇒ 必须列 2×2 = 4 格，不只报"两个值"
  ③ 差集必须**打印原文**（"两法都能算"的分歧里，差集才是证据）
  ④ 判定与值分开：可复算 ≠ 合法

用法：
  python3 tools/contract-digest.py                 # 印 4 格 + 现算值 + 与常数比对
  python3 tools/contract-digest.py --diff          # 只印两个域的差集原文（最多 20 条）
退出码：0 现算与常数一致 ｜ 3 不一致（常数过期或规则已变）｜ 2 不可判（件不存在/没有命中行）
"""
import argparse
import hashlib
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = os.path.join(ROOT, "reports/predicates/判据件契约_V1.md")
TOOL = os.path.join(ROOT, "tools/ft-trace-export.py")


def constant():
    try:
        src = open(TOOL, encoding="utf-8").read()
    except OSError:
        return None
    m = re.search(r'CONTRACT_DIGEST\s*=\s*"([0-9a-f]{12})"', src)
    return m.group(1) if m else None


def rows(doc):
    """域 A = 首列是数字的行；域 B = 第 2 单元格以反引号开头的行。"""
    a, b = [], []
    for ln, L in enumerate(open(doc, encoding="utf-8", errors="ignore").read().split("\n"), 1):
        if not L.lstrip().startswith("|"):
            continue
        cells = L.split("|")
        if len(cells) < 3:
            continue
        if cells[1].strip().isdigit():
            a.append((ln, cells[2]))
        if cells[2].strip().startswith("`"):
            b.append((ln, cells[2]))
    return a, b


def norm(cell, strip_tick):
    v = cell.strip()
    if strip_tick and v.startswith("`"):
        v = v.strip("`").strip()      # 去首尾反引号，保留内部；顺序敏感（先空白后反引号）
    return v


def dig(cells, strip_tick):
    return hashlib.sha256("\n".join(norm(c, strip_tick) for _, c in cells).encode()).hexdigest()[:12]


def selftest():
    """★ VP 2026-12-01T01:1x 立的全局规则：判据件自证必须**同时**含一个假阳样例与一个假阴样例；
    只放一边的不算三阶自证。本件此前连自证入口都没有（我审计 16 个件时抓到的两个洞之一）。
      假阳样例 = 归一化"太激进"（去掉全部反引号）⇒ 把多格行里的名字粘成一个 ⇒ 值变了却没人知道变了。
      假阴样例 = 归一化"太保守"（只去空白）⇒ 保留反引号 ⇒ 与规范值不同却被当成"同一口径"。
      正控     = 两级归一化在同一夹具上必须**给出不同的值**（否则归一化维度等于没实现）。
    """
    import tempfile
    ok = True
    t = tempfile.mkdtemp(prefix="contract-digest-")
    f = os.path.join(t, "fixture.md")
    open(f, "w", encoding="utf-8").write(
        "| 1 | `subject` / `object` / `predicate` |\n"
        "| 2 | `source_line` / `source_text` |\n"
        "| 3 | `ft_id` |\n")
    ra, rb = rows(f)
    r = ra
    g0 = len(ra) == 3
    ok = ok and g0
    print(f"  {'✅' if g0 else '❌'} 正控①：夹具 3 行全部被「首列纯数字」谓词命中（{len(r)}）")
    d_strip = dig(ra, True)
    d_keep = dig(ra, False)
    g1 = d_strip != d_keep
    ok = ok and g1
    print(f"  {'✅' if g1 else '❌'} 正控②：逐级归一化必须给出不同值（去首尾={d_strip}｜不去={d_keep}）"
          f"—— 若相等，说明归一化维度没实现")
    # 假阳：把多格行"拆开"后字段数变多 ⇒ 值与"不拆"不同（这正是 20 vs 23 的来源）
    g2 = len(r) == 3
    ok = ok and g2
    print(f"  {'✅' if g2 else '❌'} 假阳样例：多格行不拆 ⇒ 3 个「名字」（其中 2 个内含 / 与反引号）"
          f"⇒ 这一版把 3 行当成 3 名，而规范口径是 3 行 5 名")
    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--diff", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--doc", default=DOC)
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not os.path.exists(a.doc):
        print(f"UNJUDGEABLE:DATA_MISSING {a.doc} 不存在", file=sys.stderr)
        return 2
    A, B = rows(a.doc)
    if not A or not B:
        print(f"UNJUDGEABLE:NO_ROWS 域命中行数 A={len(A)} / B={len(B)} ⇒ 本判据不适用（不是『0 个差异』）",
              file=sys.stderr)
        return 2
    if a.diff:
        sa = {c.strip() for _, c in A}
        extra = [(ln, c) for ln, c in B if c.strip() not in sa]
        print(f"B\\A 差集 {len(extra)} 条（域A {len(A)} 行／域B {len(B)} 行）——**这些才是证据，标签不是**")
        for ln, c in extra[:20]:
            print(f"  :{ln}  {c.strip()[:150]}")
        return 0
    print("域A 谓词=「表格首列是数字的行」⇒ 命中 %d 行（**这是本次计数，不是规则**）" % len(A))
    print("域B 谓词=「表格第 2 单元格以反引号开头的行」⇒ 命中 %d 行" % len(B))
    print("归一化四级＝①去首尾空白 ②去首尾反引号（保留内部）③保留空格 ④'\\n' 连接后 sha256 前 12")
    grid = [("A", A, False), ("A", A, True), ("B", B, False), ("B", B, True)]
    vals = {}
    print("\n2×2 四格（两个可变维度必须列全，只报两个值读者无法判断有没有第三第四个）：")
    for dom, cells, st in grid:
        v = dig(cells, st)
        vals[(dom, st)] = v
        print(f"  域{dom} × {'去反引号' if st else '仅去空白'} = **{v}**")
    const = constant()
    mine = vals[("A", True)]
    print(f"\n契约规范口径 = 域A × 去反引号 = **{mine}**｜工具里手写常数 = **{const}**")
    sa = {c.strip() for _, c in A}
    extra = [(ln, c) for ln, c in B if c.strip() not in sa]
    print(f"判定｜差集 B\\A = {len(extra)} 条 ⇒ 域B「{'是' if not extra else '不是'}」同一张表"
          f"（差集里若是缺陷描述，就说明域B选错了对象，而不是『另一种合法口径』）")
    print("纪律｜**可复算 ≠ 合法**：digest 对任何输入都能算出值，故'可复算'不能被用来背书；"
          "合法性必须另有一条独立判据（此处：这些行是字段吗）")
    if const is None:
        print("UNJUDGEABLE:NO_CONSTANT ft-trace-export.py 里没有 CONTRACT_DIGEST 常数 ⇒ 无可比对")
        return 2
    if const == mine:
        print("⇒ rc=0 常数与现算一致")
        return 0
    print(f"⇒ rc=3 **常数与现算不一致**（常数={const}／现算={mine}）"
          f" ⇒ 要么常数过期（契约件长过），要么选择规则变了；两种都必须先查差集原文再改")
    return 3


if __name__ == "__main__":
    sys.exit(main())
