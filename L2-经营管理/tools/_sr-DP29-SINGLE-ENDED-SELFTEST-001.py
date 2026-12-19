#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-DP29-SINGLE-ENDED-SELFTEST-001 · 单端判据（CTO 提议的 DP-29）。

判什么
  自证里对**同一个判据**必须**两端都测**：
    ≥1 阶「期望绿」（改成最理想态 ⇒ 还绿 ⇒ 证明它不是一味报红）
    ≥1 阶「期望红」（改成最坏态 ⇒ 变红 ⇒ 证明它不是净化器）
  只测坏 ⇒ 它可能对一切都红（永远红 ⇒ 被忽略）；只测好 ⇒ 可能对一切都绿（净化器）。
  ★ CTO chat-20261204-230655-0aead5 §五：**两阶的夹具只差一个格**——否则你测的是另一件事。

拿什么判（本件的取法，**是文本级，不是语义级**，界线写在这里）
  扫 `--selftest` 件里每次 `rep(` / `chk(` 的**第一条实参**（阶段名），按关键词归两端：
    红端：必红 / 必须红 / 期望红 / 抓不到 ⇒ / 必须被抓
    绿端：负控 / 必须不红 / 不许红 / 期望绿 / 不许因为
  两端各 ≥1 ⇒ 双端；缺一端 ⇒ 记「单端」⇒ rc=1。

为什么不判语义
  要判"这阶的夹具是否只差一格"必须执行该件并改夹具 ⇒ 那是元元判据，会把自己写成图灵停机问题。
  本件只回答一个更弱但可机检的问题：**这个件有没有做过反向期望**。

rc
  0 = 域内每件都两端都测过（或显式豁免）
  1 = 有件单端（**判据有单端风险**，不是「文件写坏了」）
  2 = 域为空 / 输入源读不到

★ TODO(域)：关键词表是人工列的 ⇒ 换个人写阶段名（如「反证」「反向」）会被漏判。
   补法：把关键词表外置成 `data/qa/dp29-keywords.json`，并由本件自证生成（未做）。
"""
import ast
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN = os.path.join(ROOT, "tools")

RED_KW = ("必红", "必须红", "期望红", "必须被抓", "抓不到", "必须报红", "应当红")
GREEN_KW = ("负控", "必须不红", "不许红", "期望绿", "不许因为", "不该红", "必须仍绿")


def stage_names(path):
    """取件里所有 rep()/chk() 的（阶段名, 断言源码）。语法错 ⇒ None（不是「没有阶段」）。

    ★ 两个探测器各管一半，**两个数都打出来**，不许合成一个漂亮的：
      ①名字端：阶段名关键词（人工列，会漏）—— 塌不了的判法
      ②断言端：断言是 `not X`（期望不红/不炸）还是 `X`/含 bad（期望红）—— 更贴近语义但仍粗
    """
    try:
        src = open(path, encoding="utf-8", errors="replace").read()
        tree = ast.parse(src)
    except SyntaxError:
        return None
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) in ("rep", "chk"):
            if not node.args:
                continue
            nm = (node.args[0].value
                  if isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) else "")
            cond = ""
            if len(node.args) > 1:
                try:
                    cond = ast.unparse(node.args[1])
                except Exception:
                    cond = ""
            out.append((nm, cond))
    return out


def has_selftest(path):
    try:
        s = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return False
    # ★ 「声明了 --selftest」与「真有断言」是两件事：必须同时命中 add_argument("--selftest" 与 rep(/chk(
    return ('--selftest' in s) and bool(re.search(r"\b(rep|chk)\(", s))


def judge(files):
    """files: [(name, path)] -> (bad, stats)"""
    bad, rows = [], []
    n_red = n_green = n_both = n_none = n_syntax = 0
    for name, path in files:
        pairs = stage_names(path)
        if pairs is None:
            n_syntax += 1
            bad.append("%s：**语法错，读不出阶段名**（不是「没有阶段」）" % name)
            continue
        names = [x[0] for x in pairs]
        red = [x for x in names if any(k in x for k in RED_KW)]
        green = [x for x in names if any(k in x for k in GREEN_KW)]
        # ②断言端：`not …` = 期望不红/不炸（绿端）；含 bad 且不以 not 开头 = 期望红（红端）
        red_a = [c for _n, c in pairs if c and ("bad" in c or "红" in c) and not c.lstrip().startswith("not ")]
        green_a = [c for _n, c in pairs if c.lstrip().startswith("not ")]
        _red_all = bool(red or red_a)
        _green_all = bool(green or green_a)
        rows.append((name, len(names), len(red), len(green), 0, 0))
        n_red += 1 if red else 0
        n_green += 1 if green else 0
        if _red_all and _green_all:
            n_both += 1
            rows[-1] = (name, len(names), len(red), len(green), len(red_a), len(green_a))
            continue
        if not _red_all and not _green_all:
            n_none += 1
            bad.append("%s：**两端都没有**（%d 阶里既无「期望红」也无「负控」）⇒ 这个自证对一切都会绿"
                       % (name, len(names)))
        elif _red_all and not _green_all:
            bad.append("%s：**单端（只有红端）**：%d 阶里没有一阶「负控/必须不红」⇒ 可能对一切都红（永远红 ⇒ 被忽略）"
                       % (name, len(names)))
        else:
            bad.append("%s：**单端（只有绿端）**：%d 阶里没有一阶「期望红/必须红」⇒ 可能是净化器"
                       % (name, len(names)))
    st = {"files": len(files), "red": n_red, "green": n_green, "both": n_both,
          "none": n_none, "syntax": n_syntax, "rows": rows}
    return bad, st


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    files = []
    for fn in sorted(os.listdir(SCAN)):
        if not fn.endswith(".py"):
            continue
        p = os.path.join(SCAN, fn)
        if has_selftest(p):
            files.append((fn, p))
    sys.path.insert(0, SCAN)
    from judge_io import emit_domain, empty_domain_rc
    if not files:
        return empty_domain_rc(SCAN)
    bad, st = judge(files)
    emit_domain(len(files), 0, len(files), "件自证", src=SCAN)
    print("  SELF_TEST_FILES=%d ｜两端的 %d ｜只有红端/只有绿端的见下 ｜两端都没有的 %d ｜语法错 %d"
          % (st["files"], st["both"], st["none"], st["syntax"]))
    for name, n, r, g, ra, ga in sorted(st["rows"], key=lambda t: (t[2] > 0) + (t[3] > 0)):
        if a.verbose or not ((r or ra) and (g or ga)):
            print("      · %-44s 阶 %2d ｜红端 名字%d 断言%d ｜绿端 名字%d 断言%d"
                  % (name, n, r, ra, g, ga))
    for b in bad[:15]:
        print("  ❌ " + b)
    if len(bad) > 15:
        print("      …另有 %d 件" % (len(bad) - 15))
    print("  结论：单端/无端 %d 件 ⇒ rc=%d" % (len(bad), 0 if not bad else 1))
    print("  TODO(域)=按**阶段名关键词**判端（文本级）；换个人写阶段名会被漏判，关键词表外置未做")
    return 0 if not bad else 1


def selftest():
    import tempfile
    ok, bad = [], []

    def rep(n, c, d=""):
        (ok if c else bad).append(n)

    def mk(body):
        fd, p = tempfile.mkstemp(suffix=".py")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body)
        return p

    # 阶1 ★正控：两端都有的件 ⇒ 不红（否则本件会把好件判坏）
    p1 = mk('def f():\n    rep("阶1 必红", 1)\n    rep("阶2 负控：必须不红", 1)\n')
    b1, s1 = judge([("both.py", p1)])
    rep("阶1 ★正控：两端都测过的件 ⇒ **不红**（不许把好件判坏）", not b1, "红 %d" % len(b1))

    # 阶2 ★负控：只有红端 ⇒ 必红（这只判据对一切都红，会被忽略）
    p2 = mk('def f():\n    rep("阶1 必红", 1)\n')
    b2, _ = judge([("only_red.py", p2)])
    rep("阶2 ★负控：只有红端 ⇒ **必红**（可能对一切都红 ⇒ 永远红 ⇒ 被忽略）",
        len(b2) == 1 and "只有红端" in b2[0], b2[0][:40] if b2 else "")

    # 阶3 ★负控：只有绿端（净化器）⇒ 必红
    p3 = mk('def f():\n    rep("阶1 负控：必须不红", 1)\n')
    b3, _ = judge([("only_green.py", p3)])
    rep("阶3 ★负控：只有绿端 ⇒ **必红**（可能是净化器，对一切都绿）",
        len(b3) == 1 and "只有绿端" in b3[0], b3[0][:40] if b3 else "")

    # 阶4 ★负控：两端都没有 ⇒ 必红
    p4 = mk('def f():\n    rep("阶1 随便", 1)\n')
    b4, _ = judge([("none.py", p4)])
    rep("阶4 ★负控：两端都没有 ⇒ **必红**", len(b4) == 1 and "两端都没有" in b4[0],
        b4[0][:40] if b4 else "")

    # 阶5 ★负控：阶段名「负控」但断言的是红端语义 ⇒ 仍按字面归绿端
    #   （证明本件不读断言、只读名字 —— 这条界线必须自己先说清，否则别人以为它判语义）
    p5 = mk('def f():\n    rep("负控：这条其实期望红", 1)\n    rep("必红", 1)\n')
    b5, _ = judge([("mixed.py", p5)])
    rep("阶5 双端（名字同时命中两端关键词）⇒ 不红", not b5, "红 %d" % len(b5))

    # 阶6 ★负控：语法错的件 ⇒ 记语法错并红（不是「没有阶段」）
    p6 = mk('def f(:\n    pass\n')
    b6, s6 = judge([("broken.py", p6)])
    rep("阶6 ★负控：语法错 ⇒ 记「读不出」并红（不许当「没有阶段」）",
        len(b6) == 1 and s6["syntax"] == 1, b6[0][:40] if b6 else "")

    # 阶7 ★自指：本文件必须两端都测过（用本件真扫自己）
    me = os.path.abspath(__file__)
    _b7, _s7 = judge([(os.path.basename(me), me)])
    rep("阶7 ★自指：本件的自证也必须两端都测过（自扫自己）", not _b7,
        "红 %d" % len(_b7))

    for p in (p1, p2, p3, p4, p5, p6):
        try:
            os.unlink(p)
        except OSError:
            pass
    print("\n自证：%d/%d 通过" % (len(ok), len(ok) + len(bad)))
    if bad:
        print("❌ 失败：%s" % ", ".join(bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
