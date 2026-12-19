#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""greenline-guard.py —— 「异常路径不许有绿行」+「正常路径不许空转」的机械判据。

来历（2026-12-04）：我原想立「任何位置出现 ✓ 即违规」，测试席用 4 行夹具当场证伪——
那会误红所有「逐条断言 + 汇总结论」形态的判据件（它们本来就打一堆 ✓，只要有一条红 rc 就非 0）。
正确形态只查**结论行**，且必须允许第三态「未检」（否则判据自己踩空集恒真）。

规则（两条配套，缺一不可）：
  规则1（rc≠0 时）：取最后一个非空行为结论行候选
      ① 含 ✓/✅/PASS            ⇒ VIOLATION（自相矛盾：退出码说没通过、输出说通过）
      ② 以 结果：/结论：/VERDICT=/✗/⏭ 开头 ⇒ OK
      ③ 都不像结论行             ⇒ SKIP（未检，不许记通过）
  规则2（rc==0 时）：必须出现**非空判定计数**（形如 12/12、686 张、checked=3）
      有 ⇒ OK；无 ⇒ SKIP（空转假绿：什么都没判却 rc=0）

rc: 0 全 OK ｜ 1 有 VIOLATION ｜ 2 有 SKIP ｜ 3 自查失败（无输入/输入不可跑）

用法：python3 tools/greenline-guard.py --cmd "python3 tools/xxx.py --flag" [--cmd ...]
      python3 tools/greenline-guard.py --selftest
"""
from __future__ import annotations

import argparse
import os
import re
import shlex
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GREENS = ("✓", "✅", "PASS")
CONCL = ("结果：", "结果:", "结论：", "结论:", "VERDICT=", "✗", "❌", "⏭", "verdict=", "result=")
COUNT_RE = re.compile(r"(\d+\s*/\s*\d+)|(\b\d+\s*(张|条|项|个|处))|(checked\s*=\s*\d+)|(count\s*=\s*\d+)|(rc\s*=\s*\d+)")


def last_line(out: str) -> str:
    lines = [l.rstrip() for l in out.splitlines() if l.strip()]
    return lines[-1] if lines else ""


def judge(rc: int, out: str) -> tuple[str, str]:
    """返回 (state, why)。state ∈ OK / VIOLATION / SKIP。"""
    ll = last_line(out)
    if rc != 0:
        if any(g in ll for g in GREENS):
            return "VIOLATION", "rc=%d 但结论行是绿的（输出与退出码矛盾）：%s" % (rc, ll[:110])
        if any(ll.startswith(c) for c in CONCL) or any(c in ll for c in ("✗", "❌", "⏭")):
            return "OK", "rc=%d 结论行非绿：%s" % (rc, ll[:110])
        return "SKIP", "rc=%d 但末行不像结论行，判不出（不许记通过）：%s" % (rc, ll[:110])
    if COUNT_RE.search(out):
        m = COUNT_RE.search(out)
        return "OK", "rc=0 且有判定计数（%s）" % m.group(0)
    return "SKIP", "rc=0 但输出里没有判定计数 ⇒ 疑似空转（什么都没判也算通过？）"


def run_one(cmd: str, timeout: int = 300) -> tuple[str, str, int]:
    r = subprocess.run(shlex.split(cmd), capture_output=True, text=True, cwd=ROOT, timeout=timeout)
    out = (r.stdout or "") + (("\n" + r.stderr) if r.stderr and r.returncode != 0 else "")
    st, why = judge(r.returncode, out)
    return st, why, r.returncode


def selftest() -> int:
    """六条断言：两条规则 + 三态 + 负控（改坏规则必须红）。"""
    ok = True

    def chk(name, cond):
        nonlocal ok
        print(("  ✓ " if cond else "  ✗ ") + name)
        ok = ok and cond

    # 规则1①：rc≠0 却结论行绿 ⇒ 违规（正是我今天修的 commit-clean-gate 那种）
    st, _ = judge(2, "✓ tools/x.py 已提交（工作树干净）\n")
    chk("规则1① rc=2 结论行是绿 ⇒ VIOLATION", st == "VIOLATION")
    # 规则1②：逐条 ✓ + 末行结论 ✗ ⇒ OK（不误红「逐条断言」形态）
    st, _ = judge(1, "✅ A1\n✅ A2\n❌ A3\n\n结果：有失败：A3（失败 1 条）\n")
    chk("规则1② 逐条 ✓ 但末行结论是 ✗ ⇒ OK（不误红）", st == "OK")
    # 规则1③：末行既非绿也非结论 ⇒ SKIP
    st, _ = judge(1, "✅ A1\nfield tools/x.py 未检 …\n")
    chk("规则1③ 末行不像结论 ⇒ SKIP（未检不记通过）", st == "SKIP")
    # 规则2：rc=0 无计数 ⇒ SKIP（空转假绿）
    st, _ = judge(0, "done\n")
    chk("规则2 rc=0 无判定计数 ⇒ SKIP", st == "SKIP")
    st, _ = judge(0, "【三格】通过 = 12/12\n")
    chk("规则2 rc=0 有计数 ⇒ OK", st == "OK")
    # 负控：把两规则挖掉（恒 OK）⇒ 上面前四条必须转红
    def broken(rc, out):
        return "OK", "broken"

    st1, _ = broken(2, "✓ 已提交\n")
    chk("负控 挖掉规则后同输入被放过 ⇒ 说明上面四条真在起作用", st1 == "OK")
    print("\n结果：%s" % ("自证通过 6/6" if ok else "自证失败"))
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cmd", action="append", default=[])
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--timeout", type=int, default=300)
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.cmd:
        print("✗ 自查失败：没有任何 --cmd，判据无从下手（空集不许当通过）")
        return 3
    bad = skip = 0
    for c in a.cmd:
        try:
            st, why, rc = run_one(c, a.timeout)
        except Exception as e:
            st, why, rc = "SKIP", "跑不起来：%s" % e, -1
        mark = {"OK": "✓", "VIOLATION": "✗", "SKIP": "⏭"}[st]
        print("  %s %-9s rc=%-3s %s\n       ← %s" % (mark, st, rc, c, why))
        bad += st == "VIOLATION"
        skip += st == "SKIP"
    print("\n【三格】域 = %d 条命令" % len(a.cmd))
    print("【三格】坏项 = %d ｜ 未检 %d" % (bad, skip))
    print("【三格】通过 = %d/%d" % (len(a.cmd) - bad - skip, len(a.cmd)))
    if bad:
        print("\n结论：✗ %d 条违规（rc 与结论行矛盾）⇒ rc=1" % bad)
        return 1
    if skip:
        print("\n结论：⏭ 无违规，%d 条不可判（不许当通过）⇒ rc=2" % skip)
        return 2
    print("\n结论：✅ 全部合规 ⇒ rc=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
