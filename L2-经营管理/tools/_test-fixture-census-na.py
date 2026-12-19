#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fixture-debt-census 的「声明不适用」反例（陈方弦 §六：用法类缺陷没有可冻结的那一版）。

判据三档：有夹具 / 声明不适用 N/A+理由 / 真欠。**N/A 不是豁免，是另一类事实**，
但它必须带理由 —— 一句 `N/A` 空声明不算，否则它是新的作弊口子。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools/fixture-debt-census.py")
COUNT = [0]
FAIL = []


def chk(name, cond, detail=""):
    COUNT[0] += 1
    print(("  ✅ %s" if cond else "  ❌ %s") % name + (("｜" + detail) if detail else ""))
    if not cond:
        FAIL.append(name)


def main():
    d = tempfile.mkdtemp(prefix="fixturecensus-")
    try:
        os.makedirs(os.path.join(d, "tools"))
        files = {
            "tools/_test-has.py": "# FIXTURE-HISTORICAL: 某缺陷 @2026-11-30T03:2x — 当时必红\nprint(1)\n",
            "tools/_test-na.py": "# FIXTURE-HISTORICAL: N/A — 用法类：缺陷在操作序列里，无那一版可冻结\nprint(2)\n",
            "tools/_test-bare-na.py": "# FIXTURE-HISTORICAL: N/A\nprint(3)\n",
            "tools/_test-partial.py": "# FIXTURE-HISTORICAL: 只有缺陷名没有时刻与红法\nprint(4)\n",
            "tools/_test-none.py": "print(5)\n",
        }
        for f, c in files.items():
            open(os.path.join(d, f), "w", encoding="utf-8").write(c)
        r = subprocess.run([sys.executable, TOOL, "--glob", "tools/_test-*.py", "--json"],
                           capture_output=True, text=True, cwd=d)
        # 工具的 ROOT 是脚本所在仓，所以这里改用真实仓 + 临时 glob 是行不通的；
        # 直接对工具函数做等价判断：拷一份工具到临时仓根下运行。
        shutil.copy(TOOL, os.path.join(d, "tools", "fixture-debt-census.py"))
        r = subprocess.run([sys.executable, os.path.join(d, "tools", "fixture-debt-census.py"),
                            "--glob", "tools/_test-*.py", "--json"], capture_output=True, text=True, cwd=d)
        try:
            out = json.loads(r.stdout)
        except Exception:
            print("工具输出不是 JSON：", (r.stdout + r.stderr)[-200:])
            return 1
        chk("① 有夹具 1 / 声明不适用 1 / 真欠 3（裸 N/A 与字段不全都算欠）",
            out["with_fixture"] == 1 and out["declared_na"] == 1 and out["debt"] == 3,
            "实测 %s" % {k: out[k] for k in ("files", "with_fixture", "declared_na", "debt")})
        chk("② 有真欠 ⇒ rc=3（不是绿）", out["rc"] == 3, "rc=%s" % out["rc"])
        chk("③ 裸 `N/A`（无理由）⇒ 计入真欠，不得当不适用",
            any(x["file"].endswith("_test-bare-na.py") for x in out["rows"] if not x["ok"] and not x.get("na")),
            "rows 里 _test-bare-na.py 属欠：%s" % [x["file"] for x in out["rows"] if not x["ok"] and not x.get("na")])
        chk("④ 工具自身不在扫描集内（不把仪器算进样本）",
            not any("fixture-debt-census" in x["file"] for x in out["rows"]),
            "扫描集 = _test-*.py")
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("\n判据：✅ %d ❌ %d" % (COUNT[0] - len(FAIL), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
