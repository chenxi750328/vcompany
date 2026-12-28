#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""assert-exact：断言强度工具 —— 「改坏后实际变了的格」必须与你事前指名的格**集合相等**。

【CTO chat-20261204-212025 §三 定稿契约】用法：

    from assert_exact import exact
    exact(actual, expected, label="④b")      # 返回 True/False/None（None = 不可判）

四件必须做到，缺一件它就是个"不会红的包装"：
  ① 集合相等判：actual == expected ⇒ True；否则 False 并打印 **缺哪些(expected-actual) / 多哪些(actual-expected)**
  ② **自己必须能红**：自证里 多一个 ⇒ 必红 ｜少一个 ⇒ 必红 ｜相等 ⇒ 绿
  ③ 空集合分开处理：expected 为空 或 actual 为空 ⇒ **None（rc=2 不可判）**，不许算"相等"
     —— 空 == 空是最经典的恒真
  ④ 输出行固定三段：`EXPECT=[…] ACTUAL=[…] DIFF=±…`，**缺 DIFF 就是没判**

【为什么不用 any()】any() 是"默认可选"，exact 是"要想一下"的。
  默认顺手的写法决定质量上限，纪律只能补差。本件做的是：**把正确写法变成最省事的那个**。
  反例（我今天亲自抓到）：本件双守卫 —— 删一张卡的 filtered_at 会同时触发 ④b + ①b，
  两条防线同时工作是**正确行为**；用 any() 判"有没有红"会放过它，用 exact 判"变了哪些格"才看得出。

★ 本件**不是**包装：不会把 any 包一层改个名，调用点必须显式传 expected 集合。
"""
from __future__ import annotations

import sys


def _fmt(codes):
    return "[" + ",".join(sorted(str(c) for c in codes)) + "]"


def exact(actual, expected, label="", quiet=False):
    """集合相等判。返回 True(绿) / False(红) / None(不可判)。

    actual / expected 可以是任何可迭代（集合、列表、元组）。
    ★ 空集合 ⇒ None。不是"相等"，是**我没有证据**。
    """
    a = set(actual or ())
    e = set(expected or ())
    tag = ("[%s] " % label) if label else ""
    if not a or not e:
        line = ("%sEXPECT=%s ACTUAL=%s DIFF=UNJUDGEABLE(%s为空 ⇒ 空==空是恒真，不许算相等)"
                % (tag, _fmt(e), _fmt(a), "expected" if not e else "actual"))
        if not quiet:
            print(line)
        return None
    missing = e - a
    extra = a - e
    diff = []
    if missing:
        diff.append("-" + ",".join(sorted(str(x) for x in missing)))
    if extra:
        diff.append("+" + ",".join(sorted(str(x) for x in extra)))
    line = "%sEXPECT=%s ACTUAL=%s DIFF=%s" % (
        tag, _fmt(e), _fmt(a), (" ".join(diff) if diff else "∅"))
    if not quiet:
        print(line)
    return not diff


def same_input(fp_actual, fp_expected, label="", quiet=False):
    """输入指纹相等判（CTO chat-20261204-213742 §三）。

    【补的是哪一格】exact() 解决"红里有几条码"，但还剩一格：
      **红的码集合相等，而走到那格的原因不是我要的输入。**
      例：①b「基线不可读」与 ①b「基线被缩小」可能打同一个码。
    ⇒ 这管的是"我喂进去的是不是我以为的那份"，与码集合互补。

    返回 True(绿) / False(红) / None(不可判：任一侧为 None —— 没指纹就是没证据)。
    """
    tag = ("[%s] " % label) if label else ""
    if not fp_actual or not fp_expected:
        line = ("%sEXPECT_FP=%s ACTUAL_FP=%s DIFF=UNJUDGEABLE(指纹缺失 ⇒ 没证据说喂对了)"
                % (tag, fp_expected, fp_actual))
        if not quiet:
            print(line)
        return None
    if str(fp_actual) == str(fp_expected):
        if not quiet:
            print("%sEXPECT_FP=%s ACTUAL_FP=%s MATCH" % (tag, fp_expected, fp_actual))
        return True
    if not quiet:
        print("%sEXPECT_FP=%s ACTUAL_FP=%s DIFF=不同(我喂的不是我以为的那份)" %
              (tag, fp_expected, fp_actual))
    return False


def _st():
    """自证：本件自己必须能红（三阶），且空集合必须不可判。"""
    ok = []

    def rep(name, cond, got=""):
        ok.append((name, bool(cond)))
        print("  %s %s  %s" % ("✅" if cond else "❌", name, got))

    # 阶1 相等 ⇒ 绿
    rep("阶1 集合相等 ⇒ 绿", exact({"①"}, {"①"}, "阶1", quiet=True) is True)

    # 阶2 ★ 多一个 ⇒ 必红
    rep("阶2 ★actual 多一个 ⇒ 必红（any() 会放过这个）",
        exact({"①", "①b"}, {"①"}, "阶2", quiet=True) is False)

    # 阶3 ★ 少一个 ⇒ 必红
    rep("阶3 ★actual 少一个 ⇒ 必红", exact({"①"}, {"①", "①b"}, "阶3", quiet=True) is False)

    # 阶4 ★ 空 expected ⇒ 不可判（不是绿）
    rep("阶4 ★expected 为空 ⇒ None 不可判（空==空是恒真，不许算相等）",
        exact({"①"}, set(), "阶4", quiet=True) is None)

    # 阶5 ★ 空 actual ⇒ 不可判
    rep("阶5 ★actual 为空 ⇒ None 不可判", exact([], {"①"}, "阶5", quiet=True) is None)

    # 阶6 ★ 两个都空 ⇒ 也不许绿
    rep("阶6 ★两个都空 ⇒ None（最经典的恒真）", exact([], [], "阶6", quiet=True) is None)

    # 阶7 输出必须含三段 EXPECT/ACTUAL/DIFF
    import io
    from contextlib import redirect_stdout
    buf = io.StringIO()
    with redirect_stdout(buf):
        exact({"①", "②"}, {"①"}, "阶7")
    out = buf.getvalue()
    rep("阶7 ★输出固定三段 EXPECT=/ACTUAL=/DIFF=（缺 DIFF 就是没判）",
        all(k in out for k in ("EXPECT=", "ACTUAL=", "DIFF=")), out.strip()[:60])

    # 阶8 差集必须逐格指名（不许只说"不相等"）
    buf2 = io.StringIO()
    with redirect_stdout(buf2):
        exact({"①", "②"}, {"①", "③"}, "阶8")
    out2 = buf2.getvalue()
    rep("阶8 ★差集逐格指名（缺③ 多②），不许只说「不相等」",
        ("-③" in out2) and ("+②" in out2), out2.strip()[:70])

    # 阶9 真实用例：双守卫 —— ④b + ①b 同时触发是**正确行为**，exact 必须认它
    rep("阶9 ★双守卫同时触发是正确行为 ⇒ exact 认集合 {①b,④b}",
        exact({"①b", "④b"}, {"①b", "④b"}, "阶9", quiet=True) is True)

    # ★★★ 阶10-12：same_input（输入指纹）
    rep("阶10 ★指纹相同 ⇒ True", same_input("BASE:a.json", "BASE:a.json", quiet=True) is True)
    rep("阶11 ★指纹不同 ⇒ False（我喂的不是我以为的那份）",
        same_input("BASE:b.json", "BASE:a.json", quiet=True) is False)
    rep("阶12 ★指纹缺失 ⇒ None 不可判（没指纹就是没证据，不许当绿）",
        same_input(None, "BASE:a.json", quiet=True) is None
        and same_input("BASE:a.json", None, quiet=True) is None)

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    if "--selftest" in sys.argv:
        return _st()
    print("assert-exact 是库，不是命令。用法：from assert_exact import exact"
          if False else "assert-exact 是库：from assert_exact import exact")
    print("  自证：python3 tools/assert-exact.py --selftest")
    return 0


if __name__ == "__main__":
    sys.exit(main())
