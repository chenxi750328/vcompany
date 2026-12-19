#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-DP21-WRITE-SIDE-LANDING-001 · DP-21「字段无落地手段」按**写入侧**判

【依据】CTO chat-20261204-224148-f99fdf §二三：
  我原来把 DP-21 的靶子放在**读侧**（"有没有件在判它"），于是永远觉得"缺一个件"。
  他核出：DP-21 的落地手段长在**写入入口**（task-register.py:528-534 的 id 非法字符校验
  + legacy-id-mark.py 的存量标记），两者都不缺，**缺的是没人把它们连起来**。
  ⇒ 一句话：**DP-21 的靶子是写入侧，不是读侧。**

【判法】
  对每个"必须有的字段/约束"，在**写入入口文件**里找它的校验/赋值：
    命中出现在**决定是否写入的表达式**里（if / re.match / errors.append / raise） ⇒ 有落地
    只在读侧判据里出现                                          ⇒ **DP-21 成立**（只有检测，没有落地）

【rc】0 全部字段在写入侧有落地 ｜1 有字段只有检测没有落地 ｜2 输入读不到（不可判）
"""
from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_io import emit_domain   # noqa: E402
from judge_stamp import stamp      # noqa: E402
from judge_rc import declare       # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 写入入口：这些文件里的校验才算「落地」；只在 _sr-*/_test-* 里出现不算。
WRITE_ENTRIES = [
    "tools/task-register.py",
    "tools/legacy-id-mark.py",
    "tools/mem-write.py",
    "tools/mem-claim.py",
    "tools/closes-write-guard.py",
    "tools/stage-president-item.py",
]

# 待判约束：字段名 + 它应该在哪类写入入口落地 + 判定用的正则
CONSTRAINTS = [
    {"name": "task_id 非法字符", "entry": "tools/task-register.py",
     "re": r"re\.match\([^)]*A-Za-z0-9", "why": "新卡 id 含 / \\. 空白 非ASCII ⇒ 入口拦"},
    {"name": "存量卡 legacy_nonstandard_id", "entry": "tools/legacy-id-mark.py",
     "re": r"legacy_nonstandard_id", "why": "存量非法 id ⇒ 标记豁免（二段式的第二段）"},
]

# 决定「是否写入」的表达式特征：命中这些才算落地，纯读/纯打印不算
# ★ 第一版把 re.match / re.fullmatch 也当"守卫"特征 ⇒ `check = re.match(...)` 这种**赋值**被误判成落地。
#   守卫特征是"决定是否写入的表达式"，即 if/elif/raise/assert/errors.append；校验调用本身不是守卫。
GUARD = re.compile(r"\b(if|elif|raise|assert)\b|errors\.append")


def judge(entry, pat):
    """返回 (有落地, 证据行号, 原因)。"""
    p = os.path.join(ROOT, entry)
    if not os.path.isfile(p):
        return None, 0, "入口文件不存在 ⇒ 不可判"
    rx = re.compile(pat)
    for i, ln in enumerate(open(p, encoding="utf-8", errors="replace"), 1):
        if ln.lstrip().startswith("#"):
            continue
        if rx.search(ln) and GUARD.search(ln):
            return True, i, ln.strip()[:90]
    # 次一级：命中但不在守卫表达式里 ⇒ 只有提到，没有落地
    for i, ln in enumerate(open(p, encoding="utf-8", errors="replace"), 1):
        if ln.lstrip().startswith("#"):
            continue
        if rx.search(ln):
            return False, i, ln.strip()[:90]
    return False, 0, "入口里完全没有这条约束"


def report():
    declare(uses=(0, 1, 2), note="入口文件读不到 / 缺陷形态文件不可用")
    print("=== DP-21「字段无落地手段」——按**写入侧**判（不是读侧）===")
    print("  问句：这条约束在**决定要不要写**的表达式里吗？只在读侧判据里出现 ⇒ 只有检测、没有落地。")
    exists = [e for e in WRITE_ENTRIES if os.path.isfile(os.path.join(ROOT, e))]
    if not exists:
        print("  ⏸️ rc=2 不可判：一个写入入口文件都读不到（不存在 ≠ 没有落地）")
        return 2
    stamp(os.path.join(ROOT, "tools", "task-register.py"))
    bad = 0
    rows = []
    for c in CONSTRAINTS:
        ok, ln, ev = judge(c["entry"], c["re"])
        rows.append((c, ok, ln, ev))
        if ok is None:
            print("  ⏸️ %s：%s" % (c["name"], ev))
            return 2
        if ok:
            print("  ✅ %s ｜**写入侧有落地** %s:%d ｜%s" % (c["name"], c["entry"], ln, c["why"]))
            print("     证据：%s" % ev)
        else:
            bad += 1
            print("  ❌ %s ｜**只有检测没有落地**（%s:%s）｜%s" % (c["name"], c["entry"], ln or "—", ev))
    emit_domain(len(CONSTRAINTS), 0, len(CONSTRAINTS), "条约束", src=os.path.join(ROOT, "tools"))
    print("  ★ 靶子在**写入侧**：读侧判据再多，也只是事后发现；落地必须在「决定是否写入」的表达式里。")
    print("  ★ 二段式（CTO 2026-11-22 裁）：入口拦新的 + 标记存量旧的，**缺一段都不算落地**。")
    print("  TODO(域)=只判这 2 条约束；缺陷形态表里 26 类未逐条枚举到「字段→入口」映射")
    print("  结论：%d/%d 条约束在写入侧有落地 ⇒ rc=%d" % (len(CONSTRAINTS) - bad, len(CONSTRAINTS), 1 if bad else 0))
    return 1 if bad else 0


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    import tempfile
    d = tempfile.mkdtemp(prefix="dp21-")

    def mk(name, src):
        p = os.path.join(d, name)
        open(p, "w", encoding="utf-8").write(src)
        return p

    global ROOT
    _r = ROOT
    ROOT = d
    os.makedirs(os.path.join(d, "tools"), exist_ok=True)
    # 阶1 守卫表达式里有校验 ⇒ 有落地
    mk("tools/ent_ok.py", 'if not re.match(r"^[A-Za-z0-9._-]+$", tid):\n    errors.append("x")\n')
    _ok, _ln, _ = judge("tools/ent_ok.py", r"re\.match\([^)]*A-Za-z0-9")
    rep("阶1 校验出现在 if/errors.append 里 ⇒ **有落地**", _ok is True, "行 %d" % _ln)
    # 阶2 ★只有打印/读，不在守卫里 ⇒ 只有检测没有落地
    mk("tools/ent_ro.py", 'print("id 规则看看就好")\ncheck = re.match(r"^[A-Za-z0-9._-]+$", tid)\n')
    _ok2, _ln2, _ = judge("tools/ent_ro.py", r"re\.match\([^)]*A-Za-z0-9")
    rep("阶2 ★★只出现在赋值但**不在决定是否写入的表达式**里 ⇒ 判「只有检测没有落地」",
        _ok2 is False, "行 %d" % _ln2)
    # 阶3 ★注释里提到不算落地
    mk("tools/ent_cm.py", '# if re.match(r"^[A-Za-z0-9._-]+$", tid): pass\nx = 1\n')
    _ok3, _ln3, _ = judge("tools/ent_cm.py", r"re\.match\([^)]*A-Za-z0-9")
    rep("阶3 ★★注释里提到不算落地（剥注释后判）", _ok3 is False, "行 %d" % _ln3)
    # 阶4 ★入口文件不存在 ⇒ 不可判（不是"没有落地"）
    _ok4, _ln4, _e4 = judge("tools/__nope__.py", r"x")
    rep("阶4 ★★入口读不到 ⇒ **不可判(None)**（不存在 ≠ 没有落地）", _ok4 is None, _e4[:40])
    ROOT = _r
    # 阶5 ★真域：两个入口文件必须真实存在
    rep("阶5 ★★真域可枚举（不是空集）",
        all(os.path.isfile(os.path.join(ROOT, e)) for e in ("tools/task-register.py",)),
        "tools/task-register.py")
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
