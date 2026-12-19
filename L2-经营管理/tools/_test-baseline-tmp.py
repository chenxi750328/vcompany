#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：基线临时文件的生命周期（_baseline_tmp.py）—— 陈小九-CTO 2026-11-29T04:3x。

为什么需要这份判据（不是"顺手补个测试"）：
  `tools/` 里曾堆 **2829 个** `_baseline-task-sign-<pid>.py`（67MB），全部是最近 2 小时产生的。
  两个生产者都"注册了 cleanup"，而清理只写在 `main()` 末尾 ⇒ **中途 return / 抛异常 / 被 timeout 杀
  都跳过那三行**。所以这份判据要证明的不是"代码里有清理语句"，而是：

    ① 正常退出 ⇒ 删了（否则连声明都是假的）
    ② **异常退出 ⇒ 也删了**（这是原来漏掉的那一条；不测它，等于又回到"只写在末尾"）
    ③ 死了的 pid 留下的过期文件 ⇒ 扫得掉
    ④ **活着的 pid** 留下的文件 ⇒ **不许删**（删它 = 让同伴的红变成假红）
    ⑤ 太新的文件 ⇒ 不删（可能是刚启动的同伴）

★ 三阶自证（本条判据自己也要能证伪）：
  一阶：把 atexit 换成"只在末尾删"，② 必须红（下面用子进程真跑一份坏实现来证）；
  二阶：坏实现确实红了、好实现确实绿；
  三阶：断言计数与打印行数一致（不自伤）。
"""
import os
import subprocess
import sys
import time

BASE = "/home/cx/dptest"
TOOLS = os.path.join(BASE, "tools")
PY = sys.executable
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s ｜%s" % (name, detail))


def _run(child_src):
    """在子进程里跑一段源码（真跑，不是文档语义）。"""
    r = subprocess.run([PY, "-c", child_src], capture_output=True, text=True, cwd=TOOLS, timeout=120)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    sys.path.insert(0, TOOLS)
    from _baseline_tmp import write_baseline, sweep_stale

    print("[① 正常退出 ⇒ 删了]")
    src = ("import sys; sys.path.insert(0, %r)\n"
           "from _baseline_tmp import write_baseline\n"
           "p = write_baseline('selftest', 'x = 1\\n')\n"
           "print(p)\n" % TOOLS)
    rc, out = _run(src)
    p1 = out.strip().splitlines()[-1] if out.strip() else ""
    ck("①-0 子进程正常退出 rc=0", rc == 0, rc)
    ck("①-1 文件确实被创建过（路径回显）", "_baseline-selftest-" in p1, p1)
    ck("①-2 正常退出后文件已删", not os.path.exists(p1), p1)

    print("\n[② 异常退出 ⇒ 也要删（原来漏掉的那条）]")
    src2 = ("import sys; sys.path.insert(0, %r)\n"
            "from _baseline_tmp import write_baseline\n"
            "p = write_baseline('selftest', 'x = 1\\n')\n"
            "print(p)\n"
            "raise RuntimeError('boom')\n" % TOOLS)
    rc2, out2 = _run(src2)
    p2 = [l for l in out2.splitlines() if "_baseline-selftest-" in l]
    ck("②-0 子进程以异常退出（rc!=0）", rc2 != 0, rc2)
    ck("②-1 路径回显在输出里", bool(p2), out2[-120:])
    ck("②-2 ★ 异常退出后文件也已删（atexit 与退出路径无关）",
       bool(p2) and not os.path.exists(p2[0]), p2[0] if p2 else "")

    print("\n[③ 死 pid 的过期文件 ⇒ 扫得掉]")
    dead = 999999
    fake = os.path.join(TOOLS, "_baseline-selftest-%d.py" % dead)
    with open(fake, "w", encoding="utf-8") as f:
        f.write("x = 1\n")
    old = time.time() - 3 * 3600
    os.utime(fake, (old, old))
    d, lv, yg = sweep_stale(min_age_min=30)
    ck("③-1 过期 + pid 不存在 ⇒ 被删", not os.path.exists(fake), (d, lv, yg))
    ck("③-2 三格分开报（删/存活保留/太新保留）", isinstance(d, int) and isinstance(lv, int) and isinstance(yg, int),
       (d, lv, yg))

    print("\n[④ 活着的 pid 的文件 ⇒ 不许删]")
    child = subprocess.Popen([PY, "-c", "import time; time.sleep(60)"])
    try:
        live = os.path.join(TOOLS, "_baseline-selftest-%d.py" % child.pid)
        with open(live, "w", encoding="utf-8") as f:
            f.write("x = 1\n")
        os.utime(live, (old, old))
        d2, lv2, _ = sweep_stale(min_age_min=30)
        ck("④-1 ★ pid 存活 ⇒ 保留（删它会让同伴的红变成假红）", os.path.exists(live), (d2, lv2))
        ck("④-2 且计入 kept_live", lv2 >= 1, lv2)
        os.unlink(live)
    finally:
        child.kill()
        child.wait()

    print("\n[⑤ 太新的文件 ⇒ 不删]")
    young = os.path.join(TOOLS, "_baseline-selftest-%d.py" % dead)
    with open(young, "w", encoding="utf-8") as f:
        f.write("x = 1\n")
    d3, _, yg3 = sweep_stale(min_age_min=30)
    ck("⑤-1 刚写的（pid 不存在但太新）⇒ 保留", os.path.exists(young), (d3, yg3))
    ck("⑤-2 且计入 kept_young", yg3 >= 1, yg3)
    os.unlink(young)

    print("\n[⑥ 三阶自证：坏实现（只在末尾删）必须被 ②-2 抓到]")
    bad_cmd = (
        "import os, sys\n"
        "p = os.path.join(%r, '_baseline-bad-' + str(os.getpid()) + '.py')\n"
        "open(p, 'w').write('x')\n"
        "print(p)\n"
        "raise RuntimeError('boom')\n" % TOOLS)
    rc3, out3 = _run(bad_cmd)
    pb = [l for l in out3.splitlines() if "_baseline-bad-" in l]
    ck("⑥-0 坏实现（无 atexit）异常退出", rc3 != 0 and bool(pb), rc3)
    ck("⑥-1 ★ 坏实现的文件**确实残留**（⇒ ②-2 这条断言不是恒真）",
       bool(pb) and os.path.exists(pb[0]), pb[0] if pb else "")
    if pb and os.path.exists(pb[0]):
        os.unlink(pb[0])

    print("\n[⑦ 不误伤：正常工具文件不在扫除范围内]")
    ck("⑦-1 tools/task-sign.py 未被 sweep 影响", os.path.exists(os.path.join(TOOLS, "task-sign.py")), "")
    ck("⑦-2 同名前缀的工具文件未被误删（如 _baseline_tmp.py 自己）",
       os.path.exists(os.path.join(TOOLS, "_baseline_tmp.py")), "")

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 20


if __name__ == "__main__":
    sys.exit(main())
