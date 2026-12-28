#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：json-truncation-census 能不能只逮"整份输出被切片"，而放过人读片段。

一阶 正例：`print(json.dumps(x)[:3000])` ⇒ RED
一阶b 正例：`sys.stdout.write(json.dumps(x)[:N])` ⇒ RED（另一条输出通道）
二阶 反例 A：`print("prefix %s" % json.dumps(x)[:120])` ⇒ **不报**（片段=设计意图）
二阶 反例 B：`print("a", json.dumps(x)[:200])` ⇒ **不报**（多参数=摘要）
二阶 反例 C：`print(json.dumps(x))` ⇒ 不报（没切片）
二阶 反例 D：`s = json.dumps(x)[:9]` 但不打印 ⇒ 不报（本件只管输出）
三阶 自证：①`--json` 输出必须能被 strict 解析，且 `payload.rc == 进程退出码`（§9.336 ③ 对自己也适用）
        ②把"整份输出"判据去掉 ⇒ 二阶 A/B 必须翻红（证明这个过滤器不是装饰）
"""
import importlib.util as u
import io
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CEN = os.path.join(ROOT, "tools", "json-truncation-census.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def load(path):
    sp = u.spec_from_file_location("cen", path)
    m = u.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def scan_src(mod, src):
    d = tempfile.mkdtemp(prefix="jtc-")
    p = os.path.join(d, "case.py")
    io.open(p, "w", encoding="utf-8").write(src)
    return mod.scan_file(p)


def main():
    mod = load(CEN)
    print("一阶 正例：整份输出被切片")
    w, f, e = scan_src(mod, "import json\nprint(json.dumps({'a': 1}, indent=1)[:3000])\n")
    ck("`print(json.dumps(x)[:3000])` 判 RED，且 N=3000", len(w) == 1 and w[0]["n_bytes"] == 3000, w)
    ck("没有解析错误", not e, e)

    print("\n一阶b stdout.write 通道")
    w2, _f2, _e2 = scan_src(mod, "import json, sys\nsys.stdout.write(json.dumps({'a': 1})[:500])\n")
    ck("`sys.stdout.write(json.dumps(x)[:500])` 也判 RED", len(w2) == 1 and w2[0]["n_bytes"] == 500, w2)

    print("\n二阶 反例（都不许报）")
    cases = [
        ("A f-string 片段", "import json\nprint('前缀 %s' % json.dumps({'a': 1})[:120])\n"),
        ("B 多参数摘要", "import json\nprint('x =', json.dumps({'a': 1})[:200])\n"),
        ("C 没切片", "import json\nprint(json.dumps({'a': 1}))\n"),
        ("D 切了但不打印", "import json\ns = json.dumps({'a': 1})[:9]\n"),
    ]
    for name, src in cases:
        w, f, e = scan_src(mod, src)
        ck("%s ⇒ 整份切片 RED=0" % name, len(w) == 0, w)

    print("\n三阶 自证①：本件自己的 --json 必须可 strict 解析且 rc == 退出码")
    p = subprocess.run([sys.executable, CEN, "--json"], capture_output=True, text=True, cwd=ROOT)
    try:
        d = json.loads(p.stdout)
        ok_parse = True
    except Exception as ex:
        d, ok_parse = {}, False
        ck("strict 解析", False, str(ex))
    if ok_parse:
        ck("strict 解析通过", True, "%d 字节" % len(p.stdout))
        ck("payload.rc == 进程退出码", d.get("rc") == p.returncode, (d.get("rc"), p.returncode))
        ck("分母报出来了（扫描文件数 > 600）", (d.get("files_scanned_n") or 0) > 600, d.get("files_scanned_n"))

    print("\n二阶b 真件回归：agi.py `task show` 的 stdout 必须是**纯 JSON**（不含人的注记行）")
    p2 = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "agi.py"), "task", "show", "TSK-DEL-0661"],
                        capture_output=True, text=True, cwd=ROOT)
    try:
        d2 = json.loads(p2.stdout)
        ck("`agi task show` stdout 可 strict 解析（人的注记必须走 stderr）", True,
            "键 %d 个，stderr %d 字节" % (len(d2), len(p2.stderr)))
    except Exception as ex:
        ck("`agi task show` stdout 可 strict 解析（人的注记必须走 stderr）", False, str(ex))

    print("\n三阶 自证②：去掉「整份输出」判据 ⇒ 二阶 A/B 必然翻红")
    src = io.open(CEN, encoding="utf-8").read()
    mut = src.replace("            whole_out = (len(node.args) == 1 and len(all_slices) == 1",
                      "            whole_out = bool(all_slices) or (len(node.args) == 1 and len(all_slices) == 1", 1)
    ck("变异落在被断言的判据上", mut != src, "替换未生效")
    d2 = tempfile.mkdtemp(prefix="mut-")
    mp = os.path.join(d2, "mut.py")
    io.open(mp, "w", encoding="utf-8").write(mut)
    m2 = load(mp)
    w3, _f3, _e3 = scan_src(m2, "import json\nprint('前缀 %s' % json.dumps({'a': 1})[:120])\n")
    ck("变异体把 f-string 片段也判 RED（⇒ 原过滤器确实在挡假阳性）", len(w3) == 1, w3)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
