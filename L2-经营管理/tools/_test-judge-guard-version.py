#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：guard 必须回答**两个**问题（陈方瑟 2026-11-28 19:00 §二/§三/§六）。

她的诊断：我的 `_judge_guard` 只防"跑的过程中被改"（并发），
不防"两次运行之间被测件变了"（版本）——
  17:06 契约改了、19:00 我跑判据时被测件**整个运行期间一动不动** ⇒ `guard_end` 恒 True
  ⇒ 门放行，4 条红被当成"被测件坏了"。而输出里**没有任何一处写着这次判的是哪个版本**。

三阶：
  ① `guard_begin` 必须把 subject 版本打印出来（不是只返回）
  ② `summary_line` 汇总行**不含失败标记符**，且把 subject 版本钉在同一行
  ③ 同一份被测件读两次（版本没变）⇒ 稳定；中途换版本又换回（首尾 sha 相等）⇒ 必须判"不稳定"
  ④ `assertion_stale` 与 `commits_field_absent` 必须各自成词，且 stale 的 rc=2（作废，不是红）
"""
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "tools"))

import _judge_guard as g  # noqa: E402

OK = FAIL = 0
PLANNED = 13


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def main():
    td = tempfile.mkdtemp(prefix="jgv-")
    subj = os.path.join(BASE, "tools", "task-commits.py")

    print("[① guard_begin 必须把 subject 版本打出来]")
    import io
    from contextlib import redirect_stdout
    buf = io.StringIO()
    with redirect_stdout(buf):
        guard = g.guard_begin([subj])
    head = buf.getvalue()
    sha = list(guard.values())[0]
    ck("①-1 头部打出 [判件] subject=…", "[判件] subject=" in head, head.strip()[:200])
    ck("①-2 头部含该被测件的 sha（内容哈希，不是 mtime）", sha in head and len(sha) >= 8, (sha, head[:160]))

    print("\n[② 汇总行：不印失败标记符，且把 subject 版本钉在同一行]")
    buf2 = io.StringIO()
    with redirect_stdout(buf2):
        line = g.summary_line("TSK-DEL-0572", 11, 0, guard=guard)
    ck("②-1 汇总行不含失败标记符（否则 grep -c 恒 ≥1）", "❌" not in line, line)
    ck("②-2 汇总行用 ASCII 计数 PASS=11 FAIL=0（可被 grep 计数）",
       "PASS=11" in line and "FAIL=0" in line, line)
    ck("②-4 汇总行不许同时给两种写法（一个值两个值域，迟早对不上）",
       "失败 0" not in line and "✅11" not in line, line)
    ck("②-3 汇总行含 subject 版本（读者能比版本，而不是猜『被测件坏了』）", sha in line, line)

    print("\n[③ 读到两个版本 ⇒ 必须判不稳定（含『改完又改回』这一场景）]")
    f = os.path.join(td, "subj.py")
    open(f, "w").write("x = 1\n")
    g._READS.clear()
    g.guard_read(f)
    g.guard_read(f)
    ok1, bad1 = g.guard_reads_stable()
    ck("③-1 同版本读两次 ⇒ 稳定", ok1 and not bad1, bad1)

    g._READS.clear()
    g.guard_read(f)
    before = g.guard_begin([f], announce=False)
    open(f, "w").write("x = 2\n")          # 跑到一半被改
    g.guard_read(f)
    open(f, "w").write("x = 1\n")          # 又改回去（首尾 sha 相等）
    after_ok = g.guard_end(before, stream=io.StringIO())   # guard_end 会判 True（这正是洞）
    ok2, bad2 = g.guard_reads_stable()
    ck("③-2 首尾 sha 相等 ⇒ guard_end 看不出问题（洞存在的证据）", after_ok is True, after_ok)
    ck("③-3 但 reads 记录能判出来 ⇒ 本次作废", (not ok2) and bool(bad2), bad2)
    ck("③-4 作废明细带两个版本（不是只说『变了』）", any(len(v) >= 2 for v in bad2.values()), bad2)

    print("\n[④ 失败档必须各自成词（不给读者留『都是一片红』）]")
    ck("④-1 FAIL_KINDS 有 assertion_stale（断言过期 ≠ 回归失败）", "assertion_stale" in g.FAIL_KINDS,
       sorted(g.FAIL_KINDS))
    ck("④-2 FAIL_KINDS 有 commits_field_absent（rc=2/rc=3 同 kind）",
       "commits_field_absent" in g.FAIL_KINDS, sorted(g.FAIL_KINDS))
    buf3 = io.StringIO()
    with redirect_stdout(buf3):
        rc = g.verdict_tail(False, "assertion_stale")
    ck("④-3 assertion_stale ⇒ rc=2（作废，不是红）", rc == 2, rc)

    print("\n判据：✅%d 失败 %d（计划 %d）" % (OK, FAIL, PLANNED))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
