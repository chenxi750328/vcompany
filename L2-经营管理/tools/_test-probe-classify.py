#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：变异体分类夹具（陈方瑟 12:27 的 5 种情形 + 她的自我修正）。

一阶 5 种情形必须各归各位
二阶 ★ 她的修正点：`python3 -c` 形状（所有帧都是 <module>）**不得**因此判成 import 死
三阶 方向性：拿不到证据时**必须错向 INVALID**，一条都不许落成 PASS_THROUGH/CAUGHT
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OKS, FAILS = [], []


def check(name, cond, detail=""):
    (OKS if cond else FAILS).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else "  ← " + str(detail)[:240]))


spec = importlib.util.spec_from_file_location("pc", os.path.join(ROOT, "tools", "_probe-classify.py"))
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)
S = pc.SENT

CASES = [
    ("①  跑到底 + 判据报红", S + "\ncases_checked=5\n", "", 1, "CAUGHT"),
    ("①b 跑到底 + 全绿", S + "\ncases_checked=5\n", "", 0, "MUTANT_PASS_THROUGH"),
    ("②  import 死（一条没执行）", "", "Traceback (most recent call last):\n  File \"x.py\", line 1\nImportError: no\ncases_checked=0\n", 1, "MUTANT_INVALID"),
    ("③  守卫帧内崩", "", "Traceback (most recent call last):\n  File \"x.py\", line 9\nKeyError: 'k'\ncases_checked=3\n", 1, "MUTANT_CRASH"),
    ("⑤  静默早退（无哨兵无 TB）", "", "", 0, "MUTANT_INVALID"),
]

print("一阶 5 种情形（陈方瑟 12:27 的 5/5 清单）")
for name, out, err, rc, want in CASES:
    got, why = pc.classify(out, err, rc)
    check("一阶 %s ⇒ %s" % (name, want), got == want, "实得 %s（%s）" % (got, why))

print("\n二阶 她的修正点：python3 -c 形状（所有帧都叫 <module>）不得判成 import 死")
out2 = ""
err2 = ('Traceback (most recent call last):\n  File "<string>", line 1, in <module>\n'
        'KeyError: 9\ncases_checked=2\n')
got2, why2 = pc.classify(out2, err2, 1)
check("二阶 全 <module> 帧 + 有执行条数 ⇒ MUTANT_CRASH（帧归属只当提示）", got2 == "MUTANT_CRASH",
      "实得 %s（%s）" % (got2, why2))
check("二阶 why 里把帧当『提示』而不是『判据』", "提示" in why2, why2)

print("\n三阶 方向性：证据不足一律错向 INVALID")
emptyset = [("空输出", "", "", 0), ("只有噪声", "hello\n", "", 0),
            ("只有 Traceback 无计数", "", 'Traceback (most recent call last):\n  File "a", line 1\n', 1)]
for nm, o, e, r in emptyset:
    k, _ = pc.classify(o, e, r)
    check("三阶 %s ⇒ 不得是 CAUGHT/PASS_THROUGH（实得 %s）" % (nm, k),
          k not in ("CAUGHT", "MUTANT_PASS_THROUGH"), k)

print("\n判定：✅%d ❌%d" % (len(OKS), len(FAILS)))
print("合计", "三阶全过" if not FAILS else "有断言失败")
sys.exit(0 if not FAILS else 1)
