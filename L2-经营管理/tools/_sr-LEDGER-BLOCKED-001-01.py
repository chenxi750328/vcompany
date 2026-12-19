#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-LEDGER-BLOCKED-001-01：置 blocked 必须带前缀，不带就被拒。

原散文：`task-update --status blocked` 无前缀 → E_BLOCKED_NO_PREFIX（0514 实测两次被拒）

★ 判法要点（这条容易写成假的）：
  「跑一次 blocked 看 rc」不是判据 —— 它真被拒了还是因为别的原因失败（id 不存在、参数错）分不出来。
  ⇒ 本件做**对照**：
     ① 无前缀的 blocked ⇒ 必须报 E_BLOCKED_NO_PREFIX（**不是任意失败**）
     ② 有前缀的 blocked ⇒ **必须不被这条规则拒**（否则规则是恒拒，恒拒会被学会忽略）
     ③ 对照组必须用**同一个不存在的 id**：这样 ② 若失败，失败原因必然是"id 不存在"而不是本规则，
        从而证明"无前缀"是 ① 的唯一解释。
  ②③ 合起来才是"这个错误码代表这条规则"，否则只是"有东西报错了"。

判据：
  ① 错误码 E_BLOCKED_NO_PREFIX 必须在工具源码里真实存在（否则永远跑不出来）
  ② 无前缀 blocked ⇒ stderr/stdout 出现该码（不是任意 rc≠0）
  ③ 有前缀 blocked（同一不存在的 id）⇒ **不得**出现该码（证明不是恒拒）
  ④ 对照：两者 rc 都必须非 0（id 不存在），用来证明 ② 的码不是因为"id 不存在"
  ⑤ 域非空：工具文件存在

用法：python3 tools/_sr-LEDGER-BLOCKED-001-01.py [--selftest]
rc：0 绿 ｜ 1 红 ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "task-update.py")
CODE = "E_BLOCKED_NO_PREFIX"
GHOST = "TSK-DEC-0000-NONEXISTENT-FOR-PROBE"
# ★ 真实前缀集合（读源码得来，不是我猜的）：NODISPATCH: / WAITSEAT: / WAITEXTERNAL:
PREFIX = "NODISPATCH:"


TMPREG = None


def call(extra, reg=None):
    env = dict(os.environ)
    if reg:
        env["TASK_REGISTRY"] = reg
    r = subprocess.run([sys.executable, TOOL, "--id", GHOST] + extra,
                       capture_output=True, text=True, timeout=120, cwd=ROOT, env=env)
    return r.returncode, ((r.stdout or "") + (r.stderr or ""))


def make_probe_ledger():
    """★ 为什么要造临时账本：真实账本里**没有**这条 id ⇒ 工具在"事务不存在"那一步就退出了，
      根本走不到 blocked 前缀那段 ⇒ 我的探针是**空触发**（夹具三问③）。
       第一次实测就是这么假的：无前缀 rc=1，报的是「事务不存在」，我却差点当成"规则生效"。
       task-update.py 支持 TASK_REGISTRY 指向临时账本（源码 :116-127 自己写着"自测可经 TASK_REGISTRY"），
       所以在 /tmp 里造一张同构的账本，探针就能真走到被改的那条分支上。"""
    import json as _j
    import tempfile as _t
    d = _t.mkdtemp(prefix="blockprobe-")
    p = os.path.join(d, "task-registry.jsonl")
    row = {"id": GHOST, "title": "判据自证用临时事务，不得落生产账本",
           "status": "in_progress", "owner": "chenzhengqi"}
    with open(p, "w", encoding="utf-8") as f:
        f.write(_j.dumps(row, ensure_ascii=False) + "\n")
    return p


def judge(tool_src, run=True):
    bad = []
    if not tool_src:
        bad.append("⑤ 域为空：拿不到工具源码 ⇒ 空集不记通过（NONVACUOUS）")
        return bad, {}
    if CODE not in tool_src:
        bad.append("① 工具源码里没有 %s ⇒ 这条判据永远跑不出来" % CODE)
    st = {}
    if not run or bad:
        return bad, st
    probe = make_probe_ledger()
    rc0, out0 = call([], reg=probe)                      # 对照：同 id + 临时账本、不改状态
    # ★ 无前缀的探针**必须带 --reason**：不带给的是「阻塞必须提供 --reason」，
    #   那是另一条规则 ⇒ 又变成空触发（第二次实测就假在这里）。
    #   要验"无前缀"，就得给一个**有内容但没有合法前缀**的原因。
    rc1, out1 = call(["--status", "blocked", "--reason", "判据自证：故意不带合法前缀"], reg=probe)
    rc2, out2 = call(["--status", "blocked", "--reason", PREFIX + " 判据自证，不得落生产"], reg=probe)
    st = {"rc_baseline": rc0, "rc_no_prefix": rc1, "rc_prefix": rc2}
    if CODE not in out1:
        bad.append("② 无前缀 blocked 没有报 %s（实际 rc=%s）：%s" % (CODE, rc1, out1.strip().splitlines()[-1][:110] if out1.strip() else "无输出"))
    if CODE in out2:
        bad.append("③ ★有前缀 blocked **也**报了 %s ⇒ 规则是恒拒，恒拒会被学会忽略（比放行更坏）" % CODE)
    if rc1 == 0:
        bad.append("④ 无前缀 blocked 竟然 rc=0 ⇒ 规则根本没生效")
    if rc0 != 0:
        bad.append("④ 对照失败：同 id 不改状态时 rc=%s ≠ 0 ⇒ 探针没走到目标分支（原因：%s）"
                   % (rc0, out0.strip().splitlines()[-1][:90] if out0.strip() else "无输出"))
    return bad, st


def report():
    print("=== SR-LEDGER-BLOCKED-001-01 置 blocked 必须带前缀 ===")
    if not os.path.exists(TOOL):
        print("  ⏭️ 不可判：%s 不存在 ⇒ 空集不记通过" % os.path.basename(TOOL))
        return 2
    src = open(TOOL, encoding="utf-8", errors="replace").read()
    bad, st = judge(src)
    print("  域：%s（%d B）｜探针 id=%s（**故意用不存在的 id**，保证失败原因只能是本规则）"
          % (os.path.basename(TOOL), len(src.encode()), GHOST))
    print("  现读：对照 rc=%s ｜无前缀 rc=%s ｜带前缀 rc=%s"
          % (st.get("rc_baseline"), st.get("rc_no_prefix"), st.get("rc_prefix")))
    for b in bad[:6]:
        print("  ❌ " + b)
    if not bad:
        print("  ✅ ① 错误码在源码里存在")
        print("  ✅ ② 无前缀报 %s" % CODE)
        print("  ✅ ③ 带前缀**不报**该码（不是恒拒）")
        print("  ✅ ④ 对照 rc=0（探针确实走到了 blocked 分支），且无前缀 rc≠0")
    print()
    print("  结论：红 %d 项 ⇒ rc=%d" % (len(bad), 0 if not bad else 1))
    return 0 if not bad else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    SRC_OK = "def f():\n    return {'code': '%s'}\n" % CODE
    rep("阶1 合法：码在源码里 ⇒ 不许误红（只验①，不跑真工具）",
        not judge(SRC_OK, run=False)[0], "0 项")
    rep("阶2 ★坏实现：源码里没有该码 ⇒ 必须红（这条判据永远跑不出来）",
        any("①" in b for b in judge("x = 1\n", run=False)[0]), "1 项")
    rep("阶3 ★退化解：拿不到源码 ⇒ 必须判空集不许绿（NONVACUOUS）",
        any("⑤" in b for b in judge(None, run=False)[0]), "1 项")
    rep("阶4 只验①不跑时不许报 ②③④（避免把未跑当成跑过）",
        not [b for b in judge(SRC_OK, run=False)[0] if b[0] in "②③④"], "0 项")
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
