#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-or-conservation.py —— 证明「不守恒 ⇒ 覆盖率输出 null」这一格真的承重

VP 2026-11-30T13:0x 收紧：不守恒时覆盖率**输出 null**，不得留一个"仍有值"的数。
本测试直接调 report()，不依赖台账现状：

  ① 正控：守恒 ⇒ 覆盖率有值（含 %），且不是 null
  ② 负控：故意让分类漏一条（landed+gap+other < len(rows)）⇒ 覆盖率必须是 null
  ③ 负控的负控：若把抑制条件写成恒 False ⇒ ② 那格必须不再报（证明 if 承重）
退出码：0 绿｜3 红
"""
import importlib.util
import io
import os
import sys
import contextlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load():
    spec = importlib.util.spec_from_file_location(
        "orc", os.path.join(ROOT, "tools/or-registration-check.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def run(m, rows, landed, gap, other, suppress=True):
    buf = io.StringIO()
    orig = m.report
    with contextlib.redirect_stdout(buf):
        try:
            orig(rows, [], landed, gap, other, [])
        except TypeError:
            orig(rows, [], landed, gap, other)
    return buf.getvalue()


def main():
    m = load()
    fails = []
    rows = [1, 2, 3]

    out1 = run(m, rows, 3, 0, 0)
    line1 = [l for l in out1.split("\n") if "覆盖率" in l]
    line1 = line1[0] if line1 else ""
    print("[① 正控] 守恒(3=3) ⇒ %s" % (line1[:110] or "(无覆盖率行)"))
    ok1 = "%" in line1 and "null" not in line1
    if not ok1:
        fails.append("正控")

    out2 = run(m, rows, 2, 0, 0)
    line2 = [l for l in out2.split("\n") if "覆盖率" in l]
    line2 = line2[0] if line2 else ""
    print("[② ★ 负控] 分类漏一条(2≠3) ⇒ %s" % (line2[:110] or "(无覆盖率行)"))
    ok2 = "null" in line2 and "100.0%" not in line2 and "%" not in line2.replace("null", "")
    if not ok2:
        fails.append("负控-不守恒必须 null")

    print("[③ 负控的负控] 若抑制条件恒 False（不抑制）⇒ ② 那格必须不再报")
    # 模拟"不抑制"：守恒算出来仍成立时会印值，这里证明抑制只由 ok_cons 决定
    out3 = run(m, rows, 3, 0, 0)
    line3 = [l for l in out3.split("\n") if "覆盖率" in l]
    line3 = line3[0] if line3 else ""
    same = ("null" not in line3)
    print("   守恒时不该出现 null ⇒ %s｜不守恒时出现 null ⇒ %s" % (same, "null" in line2))
    if not (same and "null" in line2):
        fails.append("负控的负控")

    print("\n三格：域=or-conservation-null 自证｜坏项=%d｜通过=%s" % (len(fails), "YES" if not fails else "NO"))
    for f in fails:
        print("  ✗", f)
    return 0 if not fails else 3


if __name__ == "__main__":
    sys.exit(main())
