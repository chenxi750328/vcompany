#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""复现判据：claims-guard 的 `--update-baseline` 能把「历史被改写」洗白。

★ 这条判据的绿/红含义与别件相反，先说清：
    **红 = 洞还在**（--update-baseline 无条件接受当前前缀 sha）
    **绿 = 洞已修**（改写后推进必须被拒）
   所以 rc=1 是"抓到缺陷"，rc=0 是"缺陷已消失"。这不是判据写反了，是它的用途是回归守门：
   陈方端修完之后，本件必须自己变绿；若他还原修复，本件必须重新变红（三阶自证的第一阶）。

复现（CTO chat-20261204-173918-fe46f9 裁的三元组基线 + 判序之后仍成立）：
  1. 沙箱 20 行真账 ⇒ --update-baseline ⇒ head_sha16 = A
  2. 改写历史（前 5 真 + 15 假，**总数仍 20**）
  3. 跑判据 ⇒ 正确报红 rc=3 BASELINE-REWRITTEN（这一步是对的）
  4. 跑 --update-baseline ⇒ **rc=0，无条件把 head_sha16 改成 B**
  5. 再跑判据 ⇒ rc=0 绿  ⇒ **历史改写被洗白**

根因（ORACLE-INDEPENDENT B 类，与"基线由被测数据现算"同族）：
  推进入口把 head_sha16 取成**当前文件**的前缀 sha，于是"改写历史 + 推进基线"等价于合法。
  CTO 新加的 ③「--update-baseline 后下一轮必须绿」单独看是对的，
  但它**分不出"合法推进"与"洗白改写"** —— 必须同时要求：
    推进只在 `lines 增加` 且 `前 baseline.lines 行 sha 不变` 时允许；否则拒绝（rc≠0）。

用法：python3 tools/_test-claims-guard-baseline-launder.py [--selftest]
rc：0 洞已修（绿）｜ 1 洞仍在（红）｜ 2 不可判
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARD = os.path.join(ROOT, "tools", "claims-guard.py")
N = 20


def sh(args, env, timeout=120):
    r = subprocess.run([sys.executable, GUARD, *args], capture_output=True, text=True,
                       env=env, timeout=timeout, cwd=ROOT)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _env(sb):
    e = dict(os.environ)
    e.update({"CLAIMS_FILE": os.path.join(sb, "claims.jsonl"),
              "CLAIMS_SNAP": os.path.join(sb, "snap.json"),
              "CLAIMS_BASELINE": os.path.join(sb, "baseline.json")})
    return e


def _rows(tag, lo, hi):
    return [json.dumps({"rule_id": "%s-%03d" % (tag, i), "payload": {"n": i}},
                       ensure_ascii=False) for i in range(lo, hi)]


def run(sb=None, n=N):
    sb = sb or tempfile.mkdtemp(prefix="cg-launder-")
    if not os.path.exists(GUARD):
        return {"state": "未检", "why": "claims-guard.py 不存在"}
    e = _env(sb)
    cf = e["CLAIMS_FILE"]
    # 1) 立基线
    open(cf, "w", encoding="utf-8").write("\n".join(_rows("R", 1, n + 1)) + "\n")
    rc, out = sh(["--update-baseline"], e)
    if rc != 0:
        return {"state": "未检", "why": "第一步立基线就失败 rc=%d：%s" % (rc, out.strip()[-120:])}
    # 2) 改写历史（总数不变）
    open(cf, "w", encoding="utf-8").write("\n".join(_rows("R", 1, 6) + _rows("FAKE", 1, n - 4)) + "\n")
    rc2, out2 = sh([], e)
    if rc2 == 0:
        return {"state": "未检", "why": "改写后判据竟然直接绿 ⇒ 本件的前提不成立，无法继续测推进口"}
    # 3) 改写后推进基线
    rc3, out3 = sh(["--update-baseline"], e)
    # 4) 推进后再判
    rc4, out4 = sh([], e)
    laundered = (rc3 == 0 and rc4 == 0)
    return {"state": "红" if laundered else "绿",
            "rc2": rc2, "rc3": rc3, "rc4": rc4,
            "why": ("改写历史后 --update-baseline rc=0，随后判据 rc=0 绿 ⇒ **被洗白**" if laundered else
                    "--update-baseline 拒绝了改写后的推进（rc=%d）⇒ 洗白通道已关" % rc3),
            "detail": {"改写后判据": out2.strip().splitlines()[-1][:110],
                       "推进": out3.strip().splitlines()[-1][:110],
                       "推进后判据": out4.strip().splitlines()[-1][:110]}}


def report(r):
    print("=== claims-guard 基线洗白复核（红=洞还在 / 绿=已修）===")
    if r["state"] == "未检":
        print("  ⏭️  %s" % r["why"])
        return 2
    print("  步骤 rc：改写后判据 %s ｜ 改写后推进 %s ｜ 推进后判据 %s"
          % (r.get("rc2"), r.get("rc3"), r.get("rc4")))
    for k, v in (r.get("detail") or {}).items():
        print("    %-10s %s" % (k, v))
    print()
    print("  结果：%s —— %s" % (r["state"], r["why"]))
    if r["state"] == "红":
        print("  ★ 建议修法：推进只在 `lines 增加` 且 `前 baseline.lines 行 sha 不变` 时允许；")
        print("     否则拒绝并 rc≠0（报 BASELINE-REWRITE-ATTEMPT）。")
        print("     CTO 新加的 ③『推进后下一轮绿』要配这条，否则它把洗白动作写成合规步骤。")
    return 0 if r["state"] == "绿" else 1


def _st():
    ok = []

    def rep(nm, c, d=""):
        ok.append((nm, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + nm + (("  " + str(d)) if d else ""))

    r = run()
    rep("阶1 复现能跑到底（不是中途未检）", r["state"] in ("红", "绿"), r["state"])
    rep("阶2 改写历史后判据必须先红（否则前提不成立）", r.get("rc2", 3) != 0, "rc2=%s" % r.get("rc2"))
    # 阶3 负控：把推进换成"不推进"，必须仍然是红 ⇒ 证明红来自推进那条通道
    sb = tempfile.mkdtemp(prefix="cg-ctl-")
    e = _env(sb)
    open(e["CLAIMS_FILE"], "w", encoding="utf-8").write("\n".join(_rows("R", 1, N + 1)) + "\n")
    sh(["--update-baseline"], e)
    open(e["CLAIMS_FILE"], "w", encoding="utf-8").write("\n".join(_rows("R", 1, 6) + _rows("FAKE", 1, N - 5)) + "\n")
    rc_no_adv = sh([], e)[0]
    rep("阶3 负控：不跑推进 ⇒ 判据一直红（证明洗白只来自推进口）", rc_no_adv != 0, "rc=%d" % rc_no_adv)
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report(run())


if __name__ == "__main__":
    sys.exit(main())
