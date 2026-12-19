#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据分支「被执行」覆盖（不是"有没有写注释"）。

★ 由来（测试席 2026-12-04 20:28 对照实验）：我的 judge-branch-coverage 量的是
  `if` 旁边有没有 `# 阶N` 注释；他量的是**这条分支在 --selftest 里到底跑没跑到**。
  同一批 3 件：我报 38 条未配，他报 **3 条真缺** —— 差 10 倍，而且他那 3 条全抓在他自己身上：
  三条都是 `return 2`（域空 ⇒ 不可判）那条路，**三件判据的自证一次都没跑过它**。
  ⇒ 口径定为：**注释不作证据，执行才算证据**（注释可以补，执行不能假）。

判法：
  1) 先用 judge-branch-coverage 的 is_verdict() 找出「决定结论的分支」（含 return/rc=/append/extend）
  2) coverage --branch 跑该件的 --selftest，取 missing_branches（未被走到的分支目标）
  3) 决定结论分支的 if 行若出现在 missing_branches 的 from_line 里 ⇒ **真缺（未执行）**
  4) 该 if 行压根没被执行（line 不在 executed）⇒ 也记真缺

rc：0 决定结论分支全部被执行 ｜ 1 有未执行 ｜ 2 不可判（无 coverage / 跑不起来 / 无决定结论分支）
用法：python3 tools/judge-branch-executed.py <件> [...]
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import coverage  # noqa: E402

from importlib import import_module
_bc = import_module("judge-branch-coverage") if False else None  # 文件名带连字符，改用 exec 装载

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_bc():
    p = os.path.join(ROOT, "tools", "judge-branch-coverage.py")
    ns = {"__name__": "jbc"}
    exec(compile(open(p, encoding="utf-8").read(), p, "exec"), ns)
    return ns


def verdict_lines(path):
    bc = _load_bc()
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    out = []
    for i, ln in enumerate(lines):
        if not bc["IF"].match(ln):
            continue
        try:
            if bc["is_verdict"](lines, i):
                out.append(i + 1)
        except Exception:
            pass
    return out


def run_covered(path):
    d = tempfile.mkdtemp(prefix="cov-")
    data = os.path.join(d, ".coverage")
    env = dict(os.environ, COVERAGE_FILE=data)
    subprocess.run([sys.executable, "-m", "coverage", "run", "--branch", "--source=" + os.path.dirname(path),
                    path, "--selftest"], capture_output=True, text=True, env=env, timeout=600, cwd=ROOT)
    jp = os.path.join(d, "cov.json")
    subprocess.run([sys.executable, "-m", "coverage", "json", "-o", jp], capture_output=True, text=True, env=env, cwd=ROOT)
    if not os.path.isfile(jp):
        return None
    d2 = json.load(open(jp, encoding="utf-8"))
    key = [k for k in d2["files"] if os.path.abspath(k).endswith(os.path.basename(path))]
    if not key:
        return None
    f = d2["files"][key[0]]
    missing = f.get("missing_branches") or []
    return {"executed": set(f.get("executed_lines") or []),
            "missing_from": {m[0] for m in missing}}


def main(argv):
    files = argv[1:]
    if not files:
        print("用法: judge-branch-executed.py <件> [...]")
        return 64
    tot = bad = 0
    rows = []
    for f in files:
        if not os.path.isfile(f):
            print("⏭️ 不可判：%s 不存在" % f)
            return 2
        vs = verdict_lines(f)
        cov = run_covered(f)
        if cov is None or not vs:
            print("⏭️ 不可判：%s（coverage 无数据或无决定结论分支）" % os.path.basename(f))
            continue
        miss = [ln for ln in vs if (ln in cov["missing_from"]) or (ln not in cov["executed"])]
        tot += 1
        if miss:
            bad += 1
        rows.append((os.path.basename(f), len(vs), miss))
    if not rows:
        print("⏭️ 不可判：0 件（空集不记通过）")
        return 2
    try:
        import judge_io
        judge_io.emit_domain(domain=tot, excluded=0, unit="件判据",
                             src=os.path.join(ROOT, "tools"))  # ★ 第5键 SRC：域=tools/ 下自称有 --selftest 的件
    except Exception:
        pass
    print("【三格】域 = %d 件 ｜ **真缺（决定结论分支未被自证执行）= %d 件** ｜ 通过 = %d"
          % (tot, bad, tot - bad))
    for name, n, miss in rows:
        print("  %s ｜决定结论 %d ｜**未执行 %d** %s"
              % (name, n, len(miss), ("→ L" + ",".join(map(str, miss[:6]))) if miss else ""))
    # ★ 2026-12-04 23:36（测试席 2d8dab 第二次问同一件事 —— 说明我上次只答在信里、没答在输出里）：
    #   下游要接这一半（阶标签所在行 × coverage missing 行 求交），必须能从**输出**取到行号，
    #   而不是从我的回信里取。以下三行是稳定契约，下游按前缀解析，不要按人类可读部分解析。
    #   形态定稿：行号集合（1-based，coverage 里 missing_branches 的 from_line），**不是区间**。
    for name, n, miss in rows:
        if not miss:
            continue
        print("MISSING_FROM_LINES=%s ｜ FILE_REL=tools/%s ｜ N=%d ｜ FORM=line_set(1-based,from_line)"
              % (",".join(str(x) for x in sorted(miss)), name, len(miss)))
    print("MISSING_FORM=line_set ｜ LINES_1BASED=yes ｜ RANGES=no ｜ SRC=coverage.json:missing_branches[].from_line")
    rc = 1 if bad else 0
    print("结论：%d 件有未执行的决定结论分支 ⇒ rc=%d" % (bad, rc))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
