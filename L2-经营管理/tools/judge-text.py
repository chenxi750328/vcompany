#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""judge-text.py：对文本下结论时的共享取证器 —— 强制打印长度与首尾。

来历（CTO chat-20261204-192004-0535fb §四）：
```
「判据件里凡是对『字符串/文本』下结论的地方，必须打印被判定字符串的长度与首尾各 20 字符。」
今天四次假结论里有三次，只要那条判据当时打了长度，人一眼就能看出来（57 vs 214、13 vs 300）。
三次实例：GPU 空输出（工具没跑起来≠没有 GPU）｜"原文断句"（输入被解析器切坏）｜表格转义（渲染与解析不一致）
```
★ 为什么不写成「扫源码看有没有打长度」的元判据（我试过两次，命中率 0%）：
```
第一次：找「有排除动作却没报排除数」⇒ 71 件命中，人核后几乎全是普通循环 continue
第二次：找「对文本下结论却没打长度」⇒ 6 件命中，人核后 **6/6 是假阳性**（全是计数不是字符串判定）
⇒ 结论：**这类契约不能靠静态扫散文实现，只能靠作者在写的时候就调用同一个取证器。**
   所以本件不是"检查器"，是"取证器"——把正确的打印方式做成一行调用，让人没有理由不写。
```

用法（判据件里）：
    from judge_text import judge_text
    ok, ev = judge_text(stored, "存储值")
    if not ok:
        bad.append("…" + ev)
    # ev 形如：『存储值』len=57 head='宽口径：判据不得…' tail='…被切断' ＜注意：可疑地短＞

自证：python3 tools/judge-text.py --selftest
"""
from __future__ import annotations

import sys

HEAD = 20
# 短到这个长度以下，任何"文本断言"都该被怀疑是被切过的
SUSPICIOUS_SHORT = 40


def describe(s, label="文本", head=HEAD, tail=HEAD):
    """返回取证串：长度 + 首尾各 head/tail 字符。不是判据，是证据。"""
    if s is None:
        return "『%s』=None（对象不存在）" % label
    t = str(s)
    n = len(t)
    h = t[:head].replace("\n", "\\n")
    w = t[-tail:].replace("\n", "\\n") if n > head else ""
    ev = "『%s』len=%d head='%s'" % (label, n, h)
    if w:
        ev += " tail='%s'" % w
    if n < SUSPICIOUS_SHORT:
        ev += " ＜注意：可疑地短，先确认输入没被切坏＞"
    return ev


def judge_text(s, label="文本", min_len=None, must_contain=None, head=HEAD, tail=HEAD):
    """判文本：返回 (ok, 取证串)。取证串**无论成败都带长度与首尾**。

    min_len      —— 最短长度（低于即不通过；默认不判）
    must_contain —— 必须包含的子串（默认不判）
    """
    ev = describe(s, label, head, tail)
    if s is None:
        return False, ev
    t = str(s)
    if min_len is not None and len(t) < min_len:
        return False, ev + " ｜不通过：len=%d < 要求 %d" % (len(t), min_len)
    if must_contain is not None and must_contain not in t:
        return False, ev + " ｜不通过：不含 %r" % (must_contain,)
    return True, ev


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    long_s = "宽口径：判据不得只看有没有，必须看值有没有变。" * 5
    rep("阶1 长文本取证串含 len 与首尾", "len=%d" % len(long_s) in describe(long_s)[0:200]
        or ("len=%d" % len(long_s)) in describe(long_s), "含 len")
    rep("阶2 ★短文本必须带「可疑地短」提示（57 vs 214 那一类就是被切过）",
        "可疑地短" in describe("只 57 个字符的一小段"), "含提示")
    rep("阶3 None ⇒ 明确说对象不存在（不是空串）", "对象不存在" in describe(None), "含提示")
    rep("阶4 min_len 不足 ⇒ 不通过，且**仍然**带长度",
        (lambda r: (not r[0]) and ("len=" in r[1]))(judge_text("短", "x", min_len=40)), "False+len")
    rep("阶5 must_contain 不含 ⇒ 不通过并给出实际值",
        (lambda r: (not r[0]) and ("不含" in r[1]))(judge_text(long_s, "x", must_contain="不存在的话")), "False")
    rep("阶6 通过时取证串同样带长度（**成功也要留证据**）",
        (lambda r: r[0] and ("len=%d" % len(long_s)) in r[1])(judge_text(long_s, "x", min_len=10)), "True+len")
    rep("阶7 换行被转义成 \\n，不破坏单行日志",
        "\\n" in describe("a\nb" + "x" * 60), "含 \\n")
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        sys.exit(_st())
    print(__doc__)
    print("示例：")
    print("  " + describe("只 57 个字符的一小段", "存储值"))
    print("  " + describe("宽口径：判据不得只看有没有，必须看值有没有变。" * 3, "存储值"))
    sys.exit(0)
