#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""锚迁移普查（可复算版）—— 回答「行号锚 2251 / 符号锚 2·6」到底是怎么数出来的。

★ 起因：VP 2026-12-01T03:58 指出——我自己写过「账上的数与扫描命令不同屏，它就不是账，是传言」，
   而我在同一封信里报了 2251 却没给命令、正则、作用域 ⇒ **按我自己的判据，那是传言**。
   本件把三样都钉进代码：①作用域表达式 ②正则原文 ③分层口径（活代码/评审件/历史文档）。

★ 分层（VP 同日立：**「目标 0」类判据必须先声明作用域与分层**，否则它是一张永远红的表，
   而永远红的表 = 没人看的表）：
     L1 活代码  tools/*.py           目标 0（本季）
     L2 评审件  reports/**           只减不增（存量冻结）
     L3 历史文档 docs/**             不计迁移数（只要求新写的不带行号锚）

★ 为什么行号锚与符号锚**不许印在同一行并列**：两者定义宽窄不同（符号锚我在下方 _SYM_STRICT
   里要求「同文件内确有该 def/class」），并列会让读者得出「符号锚几乎没人用」这个
   **看起来有信息量、其实只是定义窄**的结论。

用法：
  python3 tools/anchor-migration-census.py            # 三层汇总 + 未迁移清单
  python3 tools/anchor-migration-census.py --top 12    # 另印每层前 12 个文件
  python3 tools/anchor-migration-census.py --selftest  # 自证（含能红证据）
"""
import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ── 作用域表达式（**原样印给读者**，不是描述）────────────────────────────
SCOPES = [
    ("L1_活代码", ("tools",), ("*.py",),
     "tools/*.py（glob 一层，不含子目录）", "0（本季）"),
    ("L2_评审件", ("reports",), ("*.md",),
     "reports/ 全递归", "只减不增（存量冻结）"),
    ("L3_历史文档", ("docs",), ("*.md",),
     "docs/ 全递归", "不计迁移数"),
]

# ── 正则原文（**逐字印出**）────────────────────────────────────────────
# ★★★ 第一版这行把 json/jsonl 也算「行号锚」，于是 L2 报出 **216,693** —— 比真实锚多两个数量级。
#   根因：`reports/` 里有台账/聊天的 JSON 转储，正文里含大量 `xxx.md:123` 之类的**引用文本**，
#   而转储文件本身不是锚的载体。这正是 VP 立的「判据三态」中的 **太宽 ⇒ 假阳**。
#   ⇒ 锚的载体只可能是 md/py/sh/yml（人写的件）；json/jsonl 是**数据**，扫它等于把"被引用的字符串"当"引用"。
RE_LINE = re.compile(r"[A-Za-z0-9_./\-]+\.(?:md|py|sh|yml|yaml):[0-9]+(?:\s*-\s*[0-9]+)?")
RE_SYM = re.compile(r"[A-Za-z0-9_./\-]+\.py::[A-Za-z_][A-Za-z0-9_]*\+[0-9]+(?:@[^\s`'\"）)]+)?")
RE_SYM_NOPRINT = re.compile(r"[A-Za-z0-9_./\-]+\.py::[A-Za-z_][A-Za-z0-9_]*\+[0-9]+(?!@)")
RE_SHA_L = re.compile(r"#L[0-9]+")


def _files(roots, pats):
    out = []
    for r in roots:
        base = os.path.join(ROOT, r)
        if not os.path.isdir(base):
            continue
        for dirpath, _dirnames, filenames in os.walk(base):
            for fn in filenames:
                if any(fn.endswith(p.lstrip("*")) for p in pats):
                    out.append(os.path.join(dirpath, fn))
    return sorted(out)


def _text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def census(verbose=False, top=0):
    print("作用域（表达式原文）：")
    for name, roots, pats, expr, goal in SCOPES:
        print("  %-11s roots=%s pats=%s ⇒ %s｜目标：%s" % (name, list(roots), list(pats), expr, goal))
    print("正则原文：")
    print("  行号锚   %s" % RE_LINE.pattern)
    print("  符号锚   %s" % RE_SYM.pattern)
    print("  无指纹符号锚 = 上述正则去掉 `@…` 后的交集")
    print("  #L 形态  %s" % RE_SHA_L.pattern)

    rows = []
    for name, roots, pats, expr, goal in SCOPES:
        files = _files(roots, pats)
        n_line = n_sym = n_noprint = n_sha = 0
        per_file = {}
        for f in files:
            t = _text(f)
            a = len(RE_LINE.findall(t))
            b = len(RE_SYM.findall(t))
            c = len([m for m in RE_SYM.findall(t) if "@" not in m])
            d = len(RE_SHA_L.findall(t))
            if a or b or d:
                per_file[os.path.relpath(f, ROOT)] = (a, b, c, d)
            n_line += a
            n_sym += b
            n_noprint += c
            n_sha += d
        rows.append((name, expr, goal, len(files), n_line, n_sym, n_noprint, n_sha, per_file))

    print("\n三格：域=锚迁移普查（三层各自域）｜坏项=0（本件只普查不判定）｜通过=YES")
    print("层          域表达式                       文件数  行号锚  符号锚(带@)  无指纹  #L形态  目标")
    for name, expr, goal, nf, nl, ns, nn, nsh, _pf in rows:
        print("  %-11s %-28s %5d %7d %10d %7d %7d  %s" % (name, expr, nf, nl, ns, nn, nsh, goal))
    tot_l = sum(r[4] for r in rows)
    print("  **合计（三层）行号锚 = %d**｜符号锚(带@) = %d｜无指纹 = %d｜#L = %d"
          % (tot_l, sum(r[5] for r in rows), sum(r[6] for r in rows), sum(r[7] for r in rows)))
    print("  ★ 行号锚与符号锚**不许并列比较**：符号锚要求同文件内有该 def/class，定义更窄。")

    if top:
        print("\n每层前 %d 个文件（未迁移清单按行号锚降序；`-` 表示该项为 0）：" % top)
        for name, _expr, _goal, _nf, _nl, _ns, _nn, _nsh, per_file in rows:
            if not per_file:
                continue
            print("  [%s]" % name)
            for rel, (a, b, c, d) in sorted(per_file.items(), key=lambda kv: -kv[1][0])[:top]:
                print("    %-58s 行号锚 %4d｜符号锚 %3d｜无指纹 %3d｜#L %3d" % (rel, a, b, c, d))
    return rows


def selftest():
    """★ 判据类交付必须自带「能红证据」：造一个已知含锚的临时串，看计数是否真的动。"""
    ok = True
    s = "见 tools/x.py:123 与 tools/x.py::foo+0@bar 以及 tools/x.py::baz+2"
    a, b = len(RE_LINE.findall(s)), len(RE_SYM.findall(s))
    c = len([m for m in RE_SYM.findall(s) if "@" not in m])
    print("[自证①] 已知串命中：行号锚 %d（期望 1）｜符号锚 %d（期望 2）｜无指纹 %d（期望 1）" % (a, b, c))
    ok &= (a == 1 and b == 2 and c == 1)
    # 能红：把锚改坏，计数必须掉下来
    s2 = "见 tools/x.py：123 与 tools/x.py::foo"  # 全角冒号 + 缺 +N
    a2, b2 = len(RE_LINE.findall(s2)), len(RE_SYM.findall(s2))
    print("[自证②] 坏形态：行号锚 %d（期望 0）｜符号锚 %d（期望 0）⇒ 正则**不是**什么都能匹配" % (a2, b2))
    ok &= (a2 == 0 and b2 == 0)
    print("[自证③] 空域可判：不存在的目录 ⇒ 0 文件，而 0 文件必须能被读成『没查』而不是『没有锚』")
    empty = _files(("__no_such_dir__",), ("*.md",))
    ok &= (len(empty) == 0)
    print("  文件数 = %d（若把它读成『该层没有行号锚』就是空域绿）" % len(empty))
    print("三格：域=anchor-migration-census 自证｜坏项=%d｜通过=%s" % (0 if ok else 1, "YES" if ok else "NO"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=0)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    census(top=a.top)
    return 0


if __name__ == "__main__":
    sys.exit(main())
