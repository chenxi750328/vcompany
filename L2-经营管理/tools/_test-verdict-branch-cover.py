#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""元判据：判据件里「决定结论的分支」必须有对应阶号。

来历（CTO chat-20261204-191058-f4fe60 ❸，及我的补充）：
```
CTO 造了 tools/judge-branch-coverage.py：扫 if 行，看有没有配 `# 阶N` 或 `# no-verdict`
  实测：我 3 件 37 条未配 ｜他 4 件 26 条未配 = 63 条
  裁定：先当报表不当门禁，理由「不能逼 63 条全贴标签」
★ 但 63 这个分母是虚的 —— 我的补充：if 分两种
  ① **决定结论的**：分支体里有 return <int> / rc = <int> / **bad.append(...)**
     （append 最容易被漏：它不直接写 rc，而是往"决定 rc 的那个列表"里加东西）
  ② **纯兜底**：if not s: continue / isinstance / 解析失败跳过 —— 不改变结论
  ⇒ 前者必须配阶（可静态识别，能机判）；后者只需 no-verdict 或不管
```
本件只判①，理由：**门禁的分子必须是被证明确实能改变结论的那些分支**，否则就是逼人全量重做。

用法：python3 tools/_test-verdict-branch-cover.py <判据件.py> [...]
      python3 tools/_test-verdict-branch-cover.py --selftest
rc：0 全部决定结论的分支都有阶号 ｜1 有缺 ｜2 不可判（没有可解析的文件）
"""
from __future__ import annotations

import ast
import os
import re
import sys

VERDICT_LIST_NAMES = {"problems", "bad", "fails", "errors", "issues", "violations"}
STAGE_RE = re.compile(r"#\s*(阶\s*[0-9０-９]+|no-verdict)")


def verdict_branches(src):
    """返回 [(行号, 依据)]：分支体直接/间接决定结论的那些 if。"""
    tree = ast.parse(src)
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        why = None
        for b in ast.walk(node):
            if isinstance(b, ast.Return) and isinstance(b.value, ast.Constant) \
                    and isinstance(b.value.value, int):
                why = "return %d" % b.value.value
                break
            if isinstance(b, ast.Call) and isinstance(b.func, ast.Attribute) \
                    and b.func.attr == "append" and isinstance(b.func.value, ast.Name) \
                    and b.func.value.id in VERDICT_LIST_NAMES:
                why = "%s.append" % b.func.value.id
                break
            if isinstance(b, ast.Assign):
                for tg in b.targets:
                    if isinstance(tg, ast.Name) and tg.id in ("rc", "_rc") \
                            and isinstance(b.value, ast.Constant):
                        why = "%s = %r" % (tg.id, b.value.value)
                        break
                if why:
                    break
        if why:
            out.append((node.lineno, why))
    return out


def has_stage(lines, lineno):
    """阶号/`# no-verdict` 在分支行上、上一行、或分支体内前 3 行。"""
    lo = max(0, lineno - 2)
    hi = min(len(lines), lineno + 3)
    return any(STAGE_RE.search(lines[i]) for i in range(lo, hi))


def check(path):
    src = open(path, encoding="utf-8").read()
    lines = src.splitlines()
    vb = verdict_branches(src)
    missing = [(ln, w) for ln, w in vb if not has_stage(lines, ln)]
    return len(vb), missing


def report(paths):
    print("=== 决定结论的分支是否配有阶号 ===")
    tot = tot_miss = 0
    rows = []
    parsed = 0
    for p in paths:
        if not os.path.exists(p):
            print("  ⏭️ 跳过（不存在）：%s" % p)
            continue
        try:
            n, miss = check(p)
        except SyntaxError as e:
            print("  ⏭️ 跳过（解析失败）：%s  %s" % (os.path.basename(p), e))
            continue
        parsed += 1
        tot += n
        tot_miss += len(miss)
        rows.append((os.path.basename(p), n, len(miss), miss))
    if not parsed:
        print("  ⏸️ 不可判：没有任何可解析的判据件 ⇒ 空集不许绿")
        return 2
    for name, n, m, miss in rows:
        print("  %-42s 决定结论 %-3d ｜缺阶 **%d**%s"
              % (name, n, m, "" if not m else ""))
        for ln, why in miss[:5]:
            print("      L%-4d %s" % (ln, why))
    print()
    print("【三格】域 = %d 件 ｜决定结论的分支 %d 条 ｜**缺阶 %d 条**" % (parsed, tot, tot_miss))
    print("  ★ 分母只含「能改变结论」的分支；纯兜底分支不进分母（不逼人全量重做）")
    print("  结论：缺阶 %d 条 ⇒ rc=%d" % (tot_miss, 0 if tot_miss == 0 else 1))
    return 0 if tot_miss == 0 else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    s1 = "def f(bad):\n    if x:\n        bad.append('p')  # 阶1\n"
    s2 = "def f(bad):\n    if x:\n        bad.append('p')\n"
    s3 = "def f(bad):\n    if not s:\n        continue\n"          # 纯兜底（语法上这里会错，用函数体）
    s3 = "def f(s):\n    for c in s:\n        if not c:\n            continue\n"
    s4 = "def f():\n    if x:\n        return 2  # 阶2\n"
    s5 = "def f():\n    if x:\n        return 2\n"
    rep("阶1 bad.append 分支有阶号 ⇒ 不缺", len(verdict_branches(s1)) == 1 and has_stage(s1.splitlines(), 3), "1/0")
    rep("阶2 ★bad.append 分支无阶号 ⇒ 必须计入缺阶", len(verdict_branches(s2)) == 1
        and not has_stage(s2.splitlines(), 3), "1/1")
    rep("阶3 ★纯兜底（continue）不计入分母", len(verdict_branches(s3)) == 0, "0")
    rep("阶4 return <int> 有阶号 ⇒ 不缺", len(verdict_branches(s4)) == 1 and has_stage(s4.splitlines(), 3), "1/0")
    rep("阶5 ★★return <int> 无阶号 ⇒ 计缺（这条能改变 rc，最该配阶）",
        len(verdict_branches(s5)) == 1 and not has_stage(s5.splitlines(), 3), "1/1")
    rep("阶6 ★append 到「非结论容器」（如 notes.append）**不计入**分母",
        len(verdict_branches("def f(notes):\n    if x:\n        notes.append('n')\n")) == 0, "0")
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    a = sys.argv[1:]
    if not a:
        print("用法：python3 tools/_test-verdict-branch-cover.py <判据件.py> [...] ｜--selftest")
        return 2
    if a[0] == "--selftest":
        return _st()
    return report(a)


if __name__ == "__main__":
    sys.exit(main())
