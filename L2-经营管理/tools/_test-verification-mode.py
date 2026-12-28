#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-verification-mode.py —— 关单的核验必须含「复验」（总裁 2026-12-05 12:50 裁定）

裁定出处：RUL-GATE-SIGNOFF-GAP-20261205-123420。总裁原话「是的」。

## 为什么这条规矩要机械化

`verified_by_ag` 有值 + 一封核验件，纸面上就"签过了"。但**只读交付件**与**真跑一遍命令**
在台账上完全同形。R-09 是判例：判据写「config 与 CLI 实参相等」，而实参也是执行方传的
⇒ None==None 恒绿，只有真跑才发现实现早已漂移。

## 判定序（不许并成一个码）

  未声明 verification_mode ⇒ 拒（拒绝理由=「『复核过』与『跑过』同形」）
  verification_mode=复核    ⇒ 拒（只读件不算核验通过）
  verification_mode=复验    ⇒ 放行
  verification_mode=复核+复验 ⇒ 放行

## 判据格（含负控，防恒红/恒绿）

  一阶 未声明 ⇒ 拒，且拒因点名 C4c 与裁定出处
  二阶 复核 ⇒ 拒；复验 ⇒ 放行；复核+复验 ⇒ 放行（**放行格是负控**：证明不是恒拒）
  三阶 无核验人（执行者自 done）⇒ C4c 不适用，不许拦
  三阶 存量不追溯：已 closed 的历史行不因本条变红

WEAK3 = {"tautology": "台账建不出来 ⇒ rc=2 记不可判，不记通过",
         "selfref": "裁定出处写在工具里（RUL id），基线不取被测件自己声称的",
         "emptyset": "放行格必须真放行；若实现恒拒，二阶的放行格会红"}
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import re
import tempfile

WEAK3 = {"tautology": "台账缺失 ⇒ rc=2 不可判，不记通过",
         "selfref": "裁定出处（RUL id）写在判据里，不取被测件自报",
         "emptyset": "放行格必须真放行（恒拒实现会红）"}

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPD = os.path.join(ROOT, "tools", "task-update.py")
CELLS, FAILS = [], []


def cell(n, ok, d=""):
    CELLS.append(n)
    print("  %s %s%s" % ("✓" if ok else "✗", n, ("  ← " + str(d)) if (d and not ok) else ""))
    if not ok:
        FAILS.append(n)


def sids():
    d = json.load(open(os.path.join(ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))
    return {c["clone_id"]: c["sid_current"] for c in d.get("clones") or []
            if c.get("clone_id") and c.get("sid_current")}


def fixture(status="done", extra=None):
    d = tempfile.mkdtemp(prefix="vmode-")
    p = os.path.join(d, "reg.jsonl")
    base = {"id": "T-A", "status": status, "owner_seat": "chenzhengqi", "deliverables": [],
            "blocked_by": [], "category": "DEL", "process_template": "SIMPLE"}
    rows = [base, dict(base, id="T-NOVB", verified_by_ag=None)]
    if extra:
        rows.extend(extra)
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return p


def run(reg, sid, *args):
    env = dict(os.environ, TASK_REGISTRY=reg)
    env.pop("DSH_SESSION_ID", None)
    if sid:
        env["DSH_SESSION_ID"] = sid
    r = subprocess.run([sys.executable, UPD, *args], capture_output=True, text=True, env=env, timeout=120)
    return r.returncode, r.stdout + r.stderr


def last(reg, tid="T-A"):
    rows = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()]
    got = [r for r in rows if r.get("id") == tid]
    return got[-1] if got else {}


def c4c(out):
    """从 closure 行里取 C4c 的判定（`[closure] C1=❌ C2=… C4c=✅ …`）。取不到 ⇒ "?"（不许当成通过）。"""
    m = re.search(r"C4c=(✅|❌)", out)
    return m.group(1) if m else "?"


def close_out(reg, sid, tid="T-A"):
    """走一次关单流转（done → closed），返回 (rc, out)。"""
    return run(reg, sid, "--id", tid, "--status", "closed", "--reason", "夹具：试关单")


def main():
    print("=== _test-verification-mode · 关单必须含复验（总裁 2026-12-05 裁定）===")
    S = sids()
    # 执行席与核验席必须是两个席位（C4：核验人不独立一律拒）——
    # 夹具第一版把两者都写成 chenzhengqi，于是每一格都先撞 C4，测不到 C4c。
    exe_sid = S.get("chenzhengqi")
    sid = S.get("chenfangduan")
    if not sid or not exe_sid:
        print("⏸️ rc=2 不可判：clones.json 缺 chenfangduan / chenzhengqi 的 sid")
        return 2

    # 一阶：写了核验人但没声明核验方式 ⇒ 关单必须被 C4c 拒
    reg = fixture()
    run(reg, sid, "--id", "T-A", "--verified-by", "chenfangduan", "--reason", "夹具：签核验人")
    rc, out = close_out(reg, sid)
    cell("一阶 未声明 verification_mode ⇒ 关单被拒", rc != 0, "rc=%d" % rc)
    cell("一阶 拒因点名 C4c", "C4c" in out, out[-200:])
    cell("一阶 拒因点名裁定出处/复验", ("复验" in out), out[-200:])

    # 二阶：复核 ⇒ 拒；复验 ⇒ 放行；复核+复验 ⇒ 放行（后者是负控）
    reg2 = fixture()
    run(reg2, sid, "--id", "T-A", "--verified-by", "chenfangduan", "--reason", "夹具",
        "--verification-mode", "复核")
    rc2, out2 = close_out(reg2, sid)
    cell("二阶 复核（只读件）⇒ C4c=❌", c4c(out2) == "❌", (rc2, c4c(out2)))

    reg3 = fixture()
    run(reg3, sid, "--id", "T-A", "--verified-by", "chenfangduan", "--reason", "夹具",
        "--verification-mode", "复验")
    cell("二阶 verification_mode 落库=复验", last(reg3).get("verification_mode") == "复验",
         last(reg3).get("verification_mode"))
    rc3, out3 = close_out(reg3, sid)
    cell("二阶 复验 ⇒ C4c=✅（**负控**：证明不是恒拒）", c4c(out3) == "✅", (rc3, c4c(out3)))

    reg4 = fixture()
    run(reg4, sid, "--id", "T-A", "--verified-by", "chenfangduan", "--reason", "夹具",
        "--verification-mode", "复核+复验")
    _o4 = close_out(reg4, sid)[1]
    cell("二阶 复核+复验 ⇒ C4c=✅", c4c(_o4) == "✅", _o4[-160:])

    # 三阶：无核验人 ⇒ C4c 不适用（执行者自己干完的单不许被这条挡住）
    reg5 = fixture()
    _o5 = close_out(reg5, sid, tid="T-NOVB")[1]
    cell("三阶 无核验人 ⇒ C4c=✅（不适用，不许拦）", c4c(_o5) == "✅", _o5[-160:])

    # 三阶：参数面校验——非法取值必须被 argparse 拒（取值域是总裁给的，不许自造）
    reg6 = fixture()
    rc6, out6 = run(reg6, sid, "--id", "T-A", "--verification-mode", "跑过了")
    cell("三阶 非法取值『跑过了』⇒ 拒（取值域=复核/复验/复核+复验）", rc6 != 0, "rc=%d" % rc6)

    print("\n【结果】%d 项，红 %d" % (len(CELLS), len(FAILS)))
    if FAILS:
        print("【红项】" + " ｜ ".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
