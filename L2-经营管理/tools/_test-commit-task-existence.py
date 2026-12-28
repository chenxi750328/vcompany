#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：任务号要过**两道门**（形状 + 存在），而存在性失败必须 block。

来由（陈方弦 2026-11-29T19:14 §二 §三，复算我 19:02 的事故）：
  我首行写 `[TSK-DEL-0878]` ⇒ 台账 **0 行**；真号 `TSK-DEL-0692` 有 10 行。
  §9.145 是"提取器看不见"（宽度）；这一例是"**提取器看见了，而看见的东西不存在**"（存在性）。
  他的判据：**形状校验与存在校验是两道门 —— 缺了后者，"写得像"就会通过成"就是"。**
  以及：**对不可回写的东西，警告等于放行** —— 提交信息改了就是另一个 sha ⇒ 没有 warn 档。

三阶：
  ① 已知号 ⇒ 两道门都过；未知号 ⇒ 形状过、存在不过、必须 block（rc≠0 且文案说清"0 行"）
  ② 变异：把存在性检查关掉 ⇒ 0878 必须重新"通过"（证明拦是它拦的，不是别的层拦的）
  ③ 两个入口（commit-proof.py 与 scripts/vcompany-commit.sh）强度一致，且都写 enforcement=block
"""
import importlib.util
import os
import re
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CP = os.path.join(BASE, "tools", "commit-proof.py")
SH = os.path.join(BASE, "scripts", "vcompany-commit.sh")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def load(path, name="cp"):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def main():
    cp = load(CP)
    print("[① 两道门：形状 / 存在，各自能单独判死]")
    ck("①-1 已知号 TSK-DEL-0692（真号，台账有行）⇒ 过", cp.check_task_id("[TSK-DEL-0692] x")[0] == "TSK-DEL-0692")
    _u, _why = cp.check_task_id("[TSK-DEL-0878] x")
    ck("①-2 未知号 TSK-DEL-0878 ⇒ **None**（不许返回卡号）", _u is None, _u)
    ck("①-3 文案必须写出『0 行』这个可复算的事实（不是『不存在』三个字）", "0 行" in _why, _why)
    ck("①-4 文案必须点名真号对照（我的真实事故，读者能自己复算）", "0692" in _why, _why[:120])
    _n, _why2 = cp.check_task_id("[MECH-LANDING] x")
    ck("①-5 形状门仍然在（无任务号 ⇒ 也拒）", _n is None and "没有任务号" in _why2, _why2[:80])
    ok_exist, n_rows = cp.task_exists("TSK-DEL-0692")
    ck("①-6 存在性判据本身可复算（给出行数）", ok_exist is True and n_rows >= 1, n_rows)
    ck("①-7 未知号的行数是 0（不是『查不到』）", cp.task_exists("TSK-DEL-0878") == (False, 0),
       cp.task_exists("TSK-DEL-0878"))

    print("\n[② 变异：关掉存在性检查 ⇒ 0878 必须重新通过（红是它判的）]")
    src = open(CP, encoding="utf-8").read()
    mut = src.replace("    ok, n = task_exists(tid)\n", "    ok, n = True, 1  # MUTANT\n", 1)
    ck("②-1 变异体打在存在性那一行上", mut != src)
    td = tempfile.mkdtemp(prefix="mutcp-")
    mp = os.path.join(td, "cp_mut.py")
    open(mp, "w", encoding="utf-8").write(mut)
    cpm = load(mp, "cpm")
    ck("②-2 变异体能真跑起来（不是 import 崩了冒充『红』）", hasattr(cpm, "check_task_id"))
    ck("②-3 变异后 0878 被放行 ⇒ 证明 ①-2 的红来自存在性这道门",
       cpm.check_task_id("[TSK-DEL-0878] x")[0] == "TSK-DEL-0878",
       cpm.check_task_id("[TSK-DEL-0878] x"))

    print("\n[③ 两个入口强度一致：都 block，且都写 enforcement]")
    ck("③-1 commit-proof.py 的 E_NO_TASK_ID 是 block",
       '"code": "E_NO_TASK_ID", "enforcement": "block"' in src, "见 :8xx")
    ck("③-2 脚本里的存在性失败是退出非 0（不是 ⚠️ 警告）",
       "E_TASK_ID_UNKNOWN enforcement=block" in open(SH, encoding="utf-8").read(), "见脚本")
    _sh = open(SH, encoding="utf-8").read()
    ck("③-3 脚本里 presence 判定用的是台账 grep（同一个真源，不是另一份名单）",
       'task-registry.jsonl' in _sh, "见脚本")
    # 真跑一次脚本：未知号必须被拦（不会真提交：block 在 git add 之前）
    _r = subprocess.run(["bash", SH, "--as", "陈正飞-DEV", "-m", "[TSK-DEL-0878] 判据：故意用未知号",
                         "--paths", "tools/_nonexistent-694.py"],
                        capture_output=True, text=True, timeout=300, cwd=BASE)
    ck("③-4 真跑：未知号 ⇒ rc=3 且输出 E_TASK_ID_UNKNOWN", _r.returncode == 3 and
       "E_TASK_ID_UNKNOWN" in (_r.stdout + _r.stderr), (_r.returncode, (_r.stderr or "")[:160]))
    ck("③-5 真跑：拦在提交之前（不产生提交）",
       "committed as" not in (_r.stdout + _r.stderr), (_r.stdout or "")[-120:])

    print("\n判据：PASS=%d FAIL=%d" % (OK, FAIL))
    import shutil
    shutil.rmtree(td, ignore_errors=True)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
