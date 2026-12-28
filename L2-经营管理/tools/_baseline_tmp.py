#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件「修前基线」临时文件的**生命周期**管家 —— 陈小九-CTO 2026-11-29T04:2x。

★ 起因（陈方弦 2026-11-28 19:5x 报过、今天又长回来）：
  `tools/` 里堆了 **2829 个** `_baseline-task-sign-<pid>.py`（67MB），**全部是最近 2 小时内产生的**。
  两个生产者（_test-sign-attribution-0681.py / _test-stale-hash-diagnosis-0876.py）都"注册了 cleanup"，
  于是看起来"已处理"——而真实形态是：

      cleanup = []            # ← 注册
      …
      for f in cleanup:       # ← 只有**正常走完 main** 才执行
          os.unlink(f)

  ⇒ 中途 return / 断言流程抛异常 / 被 timeout 杀 / 子进程里跑另一份自己（⑥ 递归那格）——
    都会跳过最后那三行。**"我注册了清理"与"清理真的会跑"是两件事**：
    前者是声明，后者要看**所有退出路径**。

★ 所以这里只做两件事：
  ① `write_baseline()`：写文件的同时 `atexit` 挂钩（**退出路径无关**：正常 return、sys.exit、
     未捕获异常都会跑 atexit；只有 SIGKILL 不跑，那档交给 ② 兜）。
  ② `sweep_stale()`：清掉**别的 pid 留下的、超过 min_age_min 分钟的**基线文件。
     用 pid 存活判断（`os.kill(pid, 0)`）避免误删**正在跑**的同伴：
     "看着像垃圾"与"确实是垃圾"的区别，就是那个 pid 还活着没有。

★ 为什么不写成"删全部 _baseline-*"：别的会话正在跑判据时，删它的基线 = 让它的红变成假红
  （判据自己坏了，长得像"修前必红"）。这是今晚反复出现的那条：**不能靠"看起来没人用"来删。**
"""
import atexit
import os
import re
import time

BASE = "/home/cx/dptest"
TOOLS = os.path.join(BASE, "tools")
_PAT = re.compile(r"^_baseline-(.+)-(\d+)\.py$")
_OWN = []


def write_baseline(name, src, mode="w"):
    """把修前源码写进 tools/_baseline-<name>-<pid>.py 并登记 atexit 清理。

    ★ 必须落在 tools/ 里（不能 /tmp）：修前版本要 import 得到兄弟模块，
      放 /tmp 会 ModuleNotFoundError —— 那种红是"判据自己坏了"，长得却像"修前必红"。
    """
    path = os.path.join(TOOLS, "_baseline-%s-%s.py" % (name, os.getpid()))
    with open(path, mode, encoding="utf-8") as f:
        f.write(src)
    _OWN.append(path)
    return path


def _cleanup_own():
    for p in list(_OWN):
        try:
            os.unlink(p)
        except OSError:
            pass
    del _OWN[:]


atexit.register(_cleanup_own)


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def sweep_stale(min_age_min=30, dry_run=False):
    """清掉别的 pid 的过期基线文件；返回 (deleted, kept_live, kept_young)。

    ★ 三格分开报（缺一档，"没删"与"没扫"就同形）：
      deleted     = 真删了几个
      kept_live   = 因为 pid 还活着而**故意不删**（同伴正在跑）
      kept_young  = 因为太新而保留（可能是刚起来的同伴）
    """
    now = time.time()
    me = os.getpid()
    deleted = kept_live = kept_young = 0
    try:
        names = os.listdir(TOOLS)
    except OSError:
        return 0, 0, 0
    for nm in names:
        m = _PAT.match(nm)
        if not m:
            continue
        pid = int(m.group(2))
        if pid == me:
            continue
        p = os.path.join(TOOLS, nm)
        try:
            age = (now - os.path.getmtime(p)) / 60.0
        except OSError:
            continue
        if age < min_age_min:
            kept_young += 1
            continue
        if _pid_alive(pid):
            kept_live += 1
            continue
        if not dry_run:
            try:
                os.unlink(p)
            except OSError:
                continue
        deleted += 1
    return deleted, kept_live, kept_young


if __name__ == "__main__":
    import sys
    dr = "--dry-run" in sys.argv
    d, lv, yg = sweep_stale(dry_run=dr)
    print("[baseline-sweep] 删 %d｜因 pid 存活保留 %d｜因太新保留 %d%s"
          % (d, lv, yg, "（dry-run）" if dr else ""))
