#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-commit-clean-gate.py —— commit-clean-gate 的三阶自证。

一阶 坏件必红：改一个已跟踪文件 ⇒ rc=1（不许说"干净"）
二阶 好件必绿：一个未改动的已跟踪文件 ⇒ rc=0
三阶 负控：路径不存在 ⇒ rc=2（不可判 ≠ 通过）；且"修改后复原"能回到 rc=0（不恒红）
"""
import os
import subprocess
import sys

ROOT = "/home/cx/dptest"
GATE = os.path.join(ROOT, "tools/commit-clean-gate.py")
TARGET = "tools/commit-clean-gate.py"   # 用自己当被测对象：本文件已提交后应为干净
FAILS = []


def run(*paths):
    cmd = [sys.executable, GATE]
    for p in paths:
        cmd += ["--path", p]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr)


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:200]) if not cond else ""))
    if not cond:
        FAILS.append(name)


# 三阶前置：先确认被测对象本身状态（本文件若还没提交，就先只测另外两条）
print("[一阶] 坏件必红：工作区有改动 ⇒ 不许判干净")
victim = "tools/write-path-smoke.py"
orig = open(os.path.join(ROOT, victim), encoding="utf-8").read()
try:
    with open(os.path.join(ROOT, victim), "a", encoding="utf-8") as f:
        f.write("\n# gate-selftest-touch\n")
    rc, out = run(victim)
    chk("改了文件 ⇒ rc=1 且指出未提交", rc == 1 and "未提交" in out, (rc, out[-200:]))
finally:
    open(os.path.join(ROOT, victim), "w", encoding="utf-8").write(orig)

print("[二阶] 好件必绿：未改动的已跟踪文件 ⇒ rc=0（复原后必须回到干净）")
rc, out = run(victim)
chk("复原后 ⇒ rc=0", rc == 0, (rc, out[-200:]))

print("[三阶] 负控：路径不存在 ⇒ rc=2（不可判不许当通过）")
rc, out = run("tools/__does_not_exist__.py")
chk("不存在的路径 ⇒ rc=2", rc == 2 and "不存在" in out, (rc, out[-160:]))
# 2026-12-04 补：测试席实测本件在异常路径上 rc=2 正确、stdout 却打 "✓ 已提交"（假绿行）。
# 只判 rc 抓不到这种洞 —— 必须判**输出里不许有绿行**（两向：rc 对 + 文字对）。
chk("不可判路径的 stdout 不许出现 ✓（假绿行）", "✓" not in out and "⏭" in out, (rc, out[-200:]))

print()
if FAILS:
    print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
    sys.exit(1)
print("结果：三阶全过（改动必红 / 复原必绿 / 不可判给 2）")
