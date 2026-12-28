#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：note-segment-diff 的「未闭合段名」计数必须能红（陈方思 2026-11-28 15:45）。

他的原话：「判据可以有『我不判』的分支，但不许有『我不说』的分支。忽略必须被计数并出现在输出里。」
⇒ ① 有 `【` 没 `】` ⇒ 计数 1（不是 0，也不是静默丢掉）
   ② 正常闭合 ⇒ 0（放行正例，不许常红）
   ③ mutation：把计数改成恒 0 ⇒ ① 必须变绿（证明这个数是被算出来的）
"""
import importlib.util
import sys

OK = FAIL = 0
P = "/home/cx/dptest/tools/note-segment-diff.py"


def ck(n, c, d=""):
    global OK, FAIL
    if c:
        OK += 1
        print("  ✅ %s" % n)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (n, str(d)[:300]))


def load(src=None, name="nsd"):
    spec = importlib.util.spec_from_file_location(name, src or P)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


m = load()
ck("①-1 未闭合被计数（『【措施 没写后半』⇒ 1）", m.unclosed("【问题】x【措施 y") == 1, m.unclosed("【问题】x【措施 y"))
ck("①-2 全闭合 ⇒ 0（不常红）", m.unclosed("【问题】x【措施】y") == 0, m.unclosed("【问题】x【措施】y"))
ck("①-3 空串/None ⇒ 0", m.unclosed("") == 0 and m.unclosed(None) == 0, "")
rec = m.diff_versions("X", ["【问题】a【措施】b", "【问题】c【措施 d"], 0, 1)
ck("①-4 rec 里带 unclosed_segment_name 字段（读者能看见）", "unclosed_segment_name" in rec, list(rec)[:5])
ck("①-5 该字段值 = 1", rec.get("unclosed_segment_name") == 1, rec.get("unclosed_segment_name"))

src = open(P, encoding="utf-8").read()
mut = src.replace('    return max(t.count("【") - len(SEG.findall(t)), 0)',
                  '    return 0  # 变异：恒 0', 1)
open("/home/cx/dptest/tools/_mut-unclosed.py", "w", encoding="utf-8").write(mut)
try:
    mm = load("/home/cx/dptest/tools/_mut-unclosed.py", "nsd_mut")
    ck("③-1 mutation 恒 0 ⇒ 未闭合判据失去鉴别力（证明这数是被算出来的）", mm.unclosed("【问题】x【措施 y") == 0,
       mm.unclosed("【问题】x【措施 y"))
finally:
    import os
    try:
        os.unlink("/home/cx/dptest/tools/_mut-unclosed.py")
    except OSError:
        pass

print("\n判据：✅%d ❌%d" % (OK, FAIL))
sys.exit(0 if FAIL == 0 else 1)
