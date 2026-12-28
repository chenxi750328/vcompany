#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：rc 必须取自**没有管道**的命令（陈方弦 2026-11-29T04:12 §二）。

他的现场：`cmd 2>&1 | tail -6 | cut -c1-170; echo "REAL_rc=$?"` 打出来 REAL_rc=0，而工具自己报 rc=20
—— `$?` 拿的是 `cut` 的退出码。同族三成员：`|| true`、`2>/dev/null`、**管道末端的 `$?`**。
本件钉住 `tools/rc-run.sh`：失败必须非 0、成功必须 0、管道模式取 PIPESTATUS[0]，并现场演示朴素写法会归 0。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN = os.path.join(ROOT, "tools", "rc-run.sh")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def sh(script):
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=120)
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


def main():
    rc, out, _ = sh("bash %s /tmp/rr-a.out -- python3 -c \"import sys; sys.exit(20)\"; echo rc=$?" % RUN)
    ck("失败命令：rc-run 传回 20（不是 0）", "rc=20" in out and "REAL_rc=20" in out, out[-90:])
    rc, out, _ = sh("bash %s /tmp/rr-b.out -- python3 -c \"print(1)\"; echo rc=$?" % RUN)
    ck("成功命令：rc=0", "REAL_rc=0" in out, out[-60:])
    rc, out, _ = sh("bash %s /tmp/rr-c.out --pipe TAIL -- python3 -c \"import sys; print('x'); sys.exit(20)\"; echo rc=$?" % RUN)
    ck("管道模式：取 PIPESTATUS[0] ⇒ 20，且**声明**取的是哪一位", "REAL_rc=20" in out and "pipeline=PIPESTATUS[0]" in out, out[-100:])
    rc, out, _ = sh("python3 -c \"import sys; sys.exit(20)\" 2>&1 | tail -2 | cut -c1-40; echo naive=$?")
    ck("对照：朴素写法在同一命令上给出 0（证明这条判据不是恒真）", "naive=0" in out, out[-40:])
    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
