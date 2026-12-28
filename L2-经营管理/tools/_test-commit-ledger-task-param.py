#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：提交→卡的关联走**显式参数**（方向 B），且「无单上下文」静默不做。

VP 2026-11-29T19:23 裁（三条理由，我照抄进件里，因为它们以后还会被问到）：
  ① 环境变量 ❌ 会泄漏到所有没有 task 上下文的子进程（今晚已见过一次"归一污染"）
  ② 反读 trailer ❌ 鸡生蛋（要有 trailer 才能反读，而写 trailer 正是这一步要解决的）
  ③ 参数 ✅ 显式、可测、不泄漏

补充口径（VP 加，我实现）：无 task 上下文 ⇒ **静默不做**（不 rc=2、不抛、不告警）。
  理由：**「这张提交不属于任何卡」不是错误**；只有「属于某卡但登记失败」才是错误。
  ⇒ 否则每条 infra 提交都会产生一条待提交记录 ⇒ 又一个恒红。

三阶：① 好实现（静默 + trailer + 告警不拒写）② 变异（去掉 trailer 注入 / 去掉静默）必红 ③ 调用点普查
"""
import importlib.util
import os
import re
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WC = os.path.join(BASE, "tools", "write_commit.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def load(path, name="wc"):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def main():
    wc = load(WC)
    print("[① 显式参数的三态：无上下文静默 / 有上下文加 trailer / 卡不存在则告警但不拒写]")
    m0, ch0 = wc.with_task_trailer("[MECH-LANDING] infra 提交", None)
    ck("①-1 task=None ⇒ 消息**原样**（不加 trailer、不改一个字）", m0 == "[MECH-LANDING] infra 提交" and ch0 is False, (m0, ch0))
    m1, ch1 = wc.with_task_trailer("[TSK-DEL-0692] 有卡", "TSK-DEL-0692")
    ck("①-2 task=<卡> ⇒ 追加 `Task:` trailer（提交→卡的机械入口）",
       ch1 is True and re.search(r"(?m)^Task:\s*TSK-DEL-0692$", m1), m1)
    ck("①-3 trailer 与首行标签是两处存放，但**只有一处被机器读**（标题是给人看的）",
       m1.splitlines()[0].startswith("[TSK-DEL-0692]") and "Task: TSK-DEL-0692" in m1, m1)
    m2, ch2 = wc.with_task_trailer("[TSK-DEL-0692] 有卡\n\nTask: TSK-DEL-0692", "TSK-DEL-0692")
    ck("①-4 已有 trailer ⇒ **不重复加**（重复 = 同一条信息两个存放处，改一处忘一处就断链）", ch2 is False, m2)
    ck("①-5 存在性判据给行数（可复算，不是『能查到』三个字）",
       wc.task_exists("TSK-DEL-0692")[0] is True and wc.task_exists("TSK-DEL-0878") == (False, 0),
       (wc.task_exists("TSK-DEL-0692"), wc.task_exists("TSK-DEL-0878")))

    print("\n[② 变异：去掉 trailer 注入 ⇒ ①-2 必红；去掉静默 ⇒ ①-1 必红]")
    src = open(WC, encoding="utf-8").read()
    td = tempfile.mkdtemp(prefix="mutwc-")
    mut1 = src.replace('    if not task:\n        return message, False\n',
                       '    if not task:\n        return message + "\\n\\nTask: TSK-DEL-0000", False\n', 1)
    ck("②-1 变异 A 打在'无上下文原样返回'那一行", mut1 != src)
    pA = os.path.join(td, "wcA.py"); open(pA, "w", encoding="utf-8").write(mut1)
    wcA = load(pA, "wcA")
    ck("②-2 变异 A 后 ①-1 会红（无上下文也被塞了 trailer）", wcA.with_task_trailer("x", None)[0] != "x",
       wcA.with_task_trailer("x", None)[0])
    mut2 = src.replace('    m = (message or "").rstrip()\n    return (m + "\\n\\nTask: " + str(task)) if m else ("Task: " + str(task)), True\n',
                       '    return message, False\n', 1)
    ck("②-3 变异 B 打在'真加 trailer'那一行", mut2 != src)
    pB = os.path.join(td, "wcB.py"); open(pB, "w", encoding="utf-8").write(mut2)
    wcB = load(pB, "wcB")
    ck("②-4 变异 B 后 ①-2 会红（有上下文也不加 trailer ⇒ 提交在台账里没有归属）",
       wcB.with_task_trailer("[T] x", "TSK-DEL-0692")[1] is False, wcB.with_task_trailer("[T] x", "TSK-DEL-0692"))

    print("\n[③ 调用点普查：每一处要么给参数，要么写明为什么没有]")
    sites, with_task, marked = [], 0, 0
    for f in sorted(os.listdir(os.path.join(BASE, "tools"))):
        if not f.endswith(".py") or f.startswith("_test-"):
            continue
        p = os.path.join(BASE, "tools", f)
        txt = open(p, encoding="utf-8", errors="ignore").read()
        for m in re.finditer(r"(?m)^(\s*)(?:\w*_)?commit_ledger\(([^)]*)\)", txt):
            line_no = txt[:m.start()].count("\n") + 1
            lines = txt.splitlines()
            ctx = "\n".join(lines[max(0, line_no - 4):line_no])
            sites.append((f, line_no, m.group(2)))
            if "task=" in m.group(2):
                with_task += 1
            elif "task=None 是**有理由的**" in ctx or "无 task 上下文" in ctx or "macro" in ctx:
                marked += 1
    ck("③-1 调用点总数 ≥ 12（不是『改完了』三个字，而是有分母）", len(sites) >= 12, len(sites))
    ck("③-2 显式给 task 的处数 ≥ 6（方向 B 的正面证据）", with_task >= 6, with_task)
    ck("③-3 其余每一处都在注释里点名了'为什么没有上下文'（跳过必须点名）",
       with_task + marked == len(sites), [(f, n) for f, n, a in sites if "task=" not in a][:6])
    ck("③-4 没有任何一处从环境变量取 task（env 泄漏到子进程 —— VP 19:23 裁的第①条）",
       not re.search(r"commit_ledger\([^)]*os\.environ", open(WC, encoding="utf-8").read()), "查 write_commit.py")

    print("\n判据：PASS=%d FAIL=%d" % (OK, FAIL))
    import shutil; shutil.rmtree(td, ignore_errors=True)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
