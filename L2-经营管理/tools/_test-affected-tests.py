#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：`affected-tests` 能不能按"改了哪几件"选对判据件，且**自报是下界**。

一阶 正例：判据件正文里直接出现被改文件名 ⇒ 1 跳选中；无关判据件不选
二阶 两跳：被改件 → 中间件 → 判据件 ⇒ 选中且**链路可读**（读者要知道为什么被选中）
二阶b 边界：改动没有 `tools/*.py` ⇒ 选 0 件、rc=0、并且明确说"无需选"（不许静默空跑）
三阶 真仓：`--paths tools/task-sign.py` ⇒ 选中含 `_test-signed-at-sha-write.py`（真件回归）
三阶b 自报下界：payload 必须有 `bound_note` 且含"下界"
变异 把名字匹配去掉 ⇒ 一阶/二阶必红（证明选择器真的在选择，不是恒定返回）
"""
import importlib.util as u
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "affected-tests.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def load(path=TOOL):
    sp = u.spec_from_file_location("aff", path)
    m = u.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


FAKE = {
    "_test-hit.py": "import subprocess\nsubprocess.run(['python3','tools/a.py'])\n",
    "_test-miss.py": "print('nothing to do with others')\n",
    "_test-hop.py": "import subprocess\nsubprocess.run(['python3','tools/mid.py'])\n",
    "a.py": "X = 1\n",
    "mid.py": "import subprocess\nsubprocess.run(['python3','tools/a.py'])\n",
    "b.py": "Z = 3\n",
}


def fake_module():
    m = load()
    m._tests = lambda: sorted(f for f in FAKE if f.startswith("_test"))
    m._sources = lambda: sorted(f for f in FAKE if not f.startswith("_test"))
    m._read = lambda name: FAKE.get(name, "")
    return m


def main():
    m = fake_module()
    print("一阶 直接出现 ⇒ 1 跳；无关件不选")
    sel, chain, names = m.select(["tools/a.py"])
    ck("_test-hit.py 被选中且 hops=1", sel.get("_test-hit.py") == 1, sel)
    ck("_test-miss.py 未被选中", "_test-miss.py" not in sel, sorted(sel))
    ck("链路里写明『直接出现: a.py』", any("直接出现" in c and "a.py" in c for c in chain["_test-hit.py"]), chain["_test-hit.py"])

    print("\n二阶 两跳：mid.py 引用了 a.py ⇒ 改 a.py 要连带 _test-hop.py")
    sel2, chain2, _ = m.select(["tools/a.py"])
    ck("_test-hop.py 被选中且 hops=2", sel2.get("_test-hop.py") == 2, sel2)
    ck("链路可读（写明经哪个中间件）", "mid.py" in chain2["_test-hop.py"][0], chain2["_test-hop.py"])

    print("\n二阶b 没有 tools/*.py 改动 ⇒ 0 件、rc=0、明确说无需选")
    p = subprocess.run([sys.executable, TOOL, "--paths", "data/task-registry.jsonl", "--json"],
                       capture_output=True, text=True, cwd=ROOT)
    j = json.loads(p.stdout)
    ck("rc=0 且 selected_n=0", p.returncode == 0 and j.get("selected_n") == 0, (p.returncode, j.get("selected_n")))
    ck("明说原因（不许静默空跑）", "没有 tools/*.py" in (j.get("note") or ""), j.get("note"))

    print("\n三阶 真仓：改 task-sign.py ⇒ 选中 _test-signed-at-sha-write.py")
    p2 = subprocess.run([sys.executable, TOOL, "--paths", "tools/task-sign.py", "--json"],
                        capture_output=True, text=True, cwd=ROOT)
    j2 = json.loads(p2.stdout)
    names2 = [s["test"] for s in j2.get("selected", [])]
    ck("选中 _test-signed-at-sha-write.py", "_test-signed-at-sha-write.py" in names2, names2[:6])
    ck("自报下界（bound_note 含『下界』）", "下界" in (j2.get("bound_note") or ""), j2.get("bound_note"))
    ck("选中数是个可核的数（>0 且 < 全部判据件）", 0 < j2.get("selected_n", 0) < 191, j2.get("selected_n"))

    print("\n变异 去掉名字匹配 ⇒ 选择器必空（一阶断言必红）")
    src = open(TOOL, encoding="utf-8").read()
    mut = src.replace("        hit = sorted(n for n in names if n in tsrc[t])",
                      "        hit = []", 1)
    ck("变异落在被断言的判据上", mut != src, "替换未生效")
    mp = os.path.join(ROOT, "tools", "_mut-aff-tmp.py")
    try:
        open(mp, "w", encoding="utf-8").write(mut)
        m2 = load(mp)
        m2._tests = m._tests
        m2._sources = m._sources
        m2._read = m._read
        sel3, _c3, _n3 = m2.select(["tools/a.py"])
        ck("变异体选不出 1 跳命中 ⇒ 一阶断言必红", "_test-hit.py" not in sel3, sorted(sel3))
    finally:
        if os.path.exists(mp):
            os.unlink(mp)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
