#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-todo-option-buttons.py —— 带选项的裁决卡，界面必须真能让总裁选 B

## 现场（总裁 2026-12-05 13:0x 实拍）

卡片上明明写着 A/B/C 三个选项，底部裁决行**只有一个「同意」按钮**（点下去固定投 A）。
等于：选项是装饰，总裁无法表达「选 B」——机制假承诺。

## 根因

`todo.html` 的 `optLetter()` 只认「A：」「A.」「A．」这种**带标点**的写法。
上台时选项标签常写成「A 加字段…」（字母 + 空格），正则不命中 ⇒ letters 为空
⇒ 退化成单个「同意」按钮。**判据写着有、代码走不到。**

## 判据（三阶 + 负控）

  一阶 带标点写法仍认（A：同意 ⇒ A）—— 回归保护：修新的不许弄坏旧的
  二阶 字母+空格写法必须认（A 加字段… ⇒ A）—— 本次修复点
  三阶 完全无字母时按位置补（第 0/1/2 个 ⇒ A/B/C）—— 后端只收 A/B/C，不许给出空
  负控 不相关文本不许被判成字母（「独立复核」在第 1 位 ⇒ B 而不是 A；若实现恒返回 A，这里红）

WEAK3 = {"tautology": "文件缺 optLetter ⇒ rc=2 不可判，不记通过",
         "selfref": "基线是用 card 上的真实标签文本，不取被测件自报的字母",
         "emptyset": "负控要求位置补字母真的变（A/B/C 各不相同），恒 A 实现会红"}
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys

WEAK3 = {"tautology": "拿不到 optLetter ⇒ rc=2 不可判",
         "selfref": "基线用卡片真实标签文本",
         "emptyset": "负控要求 A/B/C 各不相同，恒 A 会红"}

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "reviews-site", "todo.html")
CELLS, FAILS = [], []


def cell(n, ok, d=""):
    CELLS.append(n)
    print("  %s %s%s" % ("✓" if ok else "✗", n, ("  ← " + str(d)) if (d and not ok) else ""))
    if not ok:
        FAILS.append(n)


def helpers_js():
    s = open(PAGE, encoding="utf-8").read()
    m = re.search(r"function optText[\s\S]*?\n    function optShort[\s\S]*?\n", s)
    return (m.group(0) if m else ""), s


def run_node(fn_src):
    node = shutil.which("node")
    if not node:
        return None
    js = (fn_src + "\n;return {optText:optText,optLetter:optLetter,optShort:optShort};")
    script = ("const f=new Function(%s);const {optLetter,optShort}=f();"
              "const cases=JSON.parse(process.argv[1]);"
              "console.log(JSON.stringify(cases.map(c=>[optLetter({label:c[0],detail:'x'},c[1]),optShort({label:c[0]})])));"
              % json.dumps(js))
    r = subprocess.run([node, "-e", script,
                        json.dumps([["A：同意", 0], ["A 加字段但只记录不拦", 0],
                                    ["插件包明确豁免", 0], ["独立复核意见", 1],
                                    ["先不裁", 2]])],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return {"error": (r.stderr or "")[-300:]}
    return json.loads(r.stdout.strip())


def real_opt_text(src):
    m = re.search(r"function optText\s*\(o\)\s*\{[\s\S]*?\n\}", src)
    return m.group(0) if m else ""


def run_node_generic(fn_src, fname, opttext_src, cases):
    node = shutil.which("node")
    if not node:
        return {"error": "node 不可用"}
    js = (opttext_src + "\n" + fn_src + "\n;return %s;" % fname)
    script = ("const f=new Function('optText', %s)(function(mk){return function(o){return typeof o==='string'?o:"
              "((o.label||o.id||'')+((o.detail||o.text)?(' — '+(o.detail||o.text)):''));};});"
              "const cases=JSON.parse(process.argv[1]);"
              "console.log(JSON.stringify(cases.map(c=>[f({label:c[0],detail:'x'},c[1]),''])));"
              % json.dumps(js))
    r = subprocess.run([node, "-e", script, json.dumps(cases)], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return {"error": (r.stderr or "")[-300:]}
    return json.loads(r.stdout.strip())


def main():
    print("=== _test-todo-option-buttons · 选项按钮必须真能选 ===")
    fn_src, page = helpers_js()
    if not fn_src:
        print("⏸️ rc=2 不可判：reviews-site/todo.html 里找不到 optText/optLetter/optShort")
        return 2
    got = run_node(fn_src)
    if got is None or isinstance(got, dict):
        print("⏸️ rc=2 不可判：node 不可用或执行失败（%s）" % (got or {}).get("error", ""))
        return 2

    letters = [g[0] for g in got]
    cell("一阶 带标点写法仍认（『A：同意』⇒ A）", letters[0] == "A", letters[0])
    cell("二阶 字母+空格写法必须认（『A 加字段…』⇒ A）", letters[1] == "A", letters[1])
    cell("三阶 无字母按位置补（第 0 个 ⇒ A）", letters[2] == "A", letters[2])
    cell("负控 同名文本在第 1 位 ⇒ B（不是恒 A）", letters[3] == "B", letters[3])
    cell("负控 第 2 位 ⇒ C（三档各不相同）", letters[4] == "C", letters[4])
    cell("短标签不许为空（按钮上要能看见选什么）", all(g[1] for g in got), [g[1] for g in got])

    # 卡面徽标：<ruling-card> 也必须能把「无前缀 / 甲乙丙」的选项对到 A/B/C，
    # 否则卡片上三个选项没有字母，按钮上有字母，人还是对不上（总裁看的就是卡面）。
    rc_js = os.path.join(ROOT, "reviews-site", "shared", "ruling-card.js")
    rc_src = open(rc_js, encoding="utf-8").read() if os.path.exists(rc_js) else ""
    m2 = re.search(r"const _ZH[\s\S]*?\n}\n", rc_src)
    if not m2:
        cell("卡面 ruling-card 能从无前缀/甲乙丙选项推字母", False, "找不到 _ZH/optLetter 实现")
    else:
        got2 = run_node_generic(m2.group(0), "optLetter", real_opt_text(rc_src),
                               [["加字段但只记录不拦（先观察一个月）", 0], ["加字段且关单必须含复验", 1],
                                ["不加字段，改为核验件必须附复验", 2], ["甲·先并派发口（推荐）", 0],
                                ["乙·引擎本体上生产", 1], ["A：同意", 0]])
        if isinstance(got2, dict) or got2 is None:
            cell("卡面 ruling-card 能从无前缀/甲乙丙选项推字母", False, str(got2))
        else:
            exp = ["A", "B", "C", "A", "B", "A"]
            cell("卡面 ruling-card 能从无前缀/甲乙丙选项推字母",
                 [g[0] for g in got2] == exp, [g[0] for g in got2])

    # 结构性检查：有选项就必须按选项渲按钮，不许退化成单个「同意」
    cell("渲染分支：有 options ⇒ 逐项渲按钮（不是 else 分支的单个同意）",
         "if(letters.length){" in page.replace(" ", "") or "_opts.forEach" in page, "未找到逐项渲染")

    print("\n【结果】%d 项，红 %d" % (len(CELLS), len(FAILS)))
    if FAILS:
        print("【红项】" + " ｜ ".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
