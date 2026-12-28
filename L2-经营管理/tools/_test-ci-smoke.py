#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-ci-smoke.py —— 固定冒烟集自身的**三阶自证**（R-20261211）。

一阶 坏件必红：站点指到死端口 ⇒ 页面/接口全红 ⇒ rc=1（证明它真的会红，不是恒绿）
二阶 不可判定不许当通过：--fast 会产生 SKIP ⇒ rc=2（SKIP ≠ PASS）
三阶 好件必绿：正常站点 ⇒ rc=0（证明前面的红只来自被测对象，不是判据自己发疯）
"""
import os
import subprocess
import sys

ROOT = "/home/cx/dptest"
TOOL = os.path.join(ROOT, "tools/ci-smoke.py")
FAILS = []


def run(args, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    r = subprocess.run([sys.executable, TOOL] + args, capture_output=True, text=True, cwd=ROOT, env=e, timeout=600)
    return r.returncode, r.stdout + r.stderr


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:200]) if not cond else ""))
    if not cond:
        FAILS.append(name)


print("[一阶] 坏件必红：CI_SMOKE_SITE=http://127.0.0.1:1 ⇒ 页面/接口全红 ⇒ rc=1")
rc, out = run(["--fast"], {"CI_SMOKE_SITE": "http://127.0.0.1:1"})
chk("死端口 ⇒ rc=1 且坏项>0", rc == 1 and "坏项 = 0" not in out, (rc, [l for l in out.splitlines() if "坏项" in l]))

print("[二阶] SKIP 不许当通过：--fast 有跳过项 ⇒ rc=2")
rc2, out2 = run(["--fast"])
chk("有 SKIP ⇒ rc=2", rc2 == 2 and "SKIP 不许当通过" in out2, (rc2, [l for l in out2.splitlines() if "结论" in l]))

print("[三阶] 好件必绿：全量 ⇒ rc=0（红只来自被测对象）")
rc3, out3 = run([])
chk("全量 ⇒ rc=0", rc3 == 0 and "全绿" in out3, (rc3, [l for l in out3.splitlines() if "结论" in l or "坏项" in l]))

print()
if FAILS:
    print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
    sys.exit(1)
print("结果：三阶全过（坏件红 / SKIP 给 2 / 好件绿）")
