#!/usr/bin/env python3
"""判据件：行号引用必须与 blob 同现（陈方弦 2026-11-29T01:22 的实证：:1065 漂到 :1077）。

一阶 正例：引用带 @blob 且在该 blob 上确实是那一行 ⇒ rc=0（并报 drift）
二阶 反例 A：只给行号不给 blob ⇒ rc=2 unverifiable（**不是** ok）
二阶 反例 B：行号超界 ⇒ rc=20（错地址，不许说成"过时"）
三阶 变异：把"没带 blob"判成 ok ⇒ 反例 A 翻红
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "line-ref.py")
TARGET = "tools/line-ref.py"
OKS, FAILS = [], []


def check(n, c, d=""):
    (OKS if c else FAILS).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← %s" % d) if d != "" else ""))


def run(spec, tool=TOOL):
    r = subprocess.run([sys.executable, tool, spec], capture_output=True, text=True, cwd=ROOT)
    return r.returncode, r.stdout + r.stderr


def main():
    blob = subprocess.run(["git", "rev-parse", "--short", "HEAD:%s" % TARGET], capture_output=True,
                          text=True, cwd=ROOT).stdout.strip()
    print("目标 %s @ blob %s" % (TARGET, blob))

    print("一阶 带 blob 的正例")
    rc, out = run("%s:1@%s" % (TARGET, blob))
    check("rc=0", rc == 0, out[-160:])
    check("结论是 ok（不是 unverifiable）", "结论：ok" in out, out[-120:])

    print("\n二阶 A：只给行号不给 blob ⇒ unverifiable")
    rc, out = run("%s:1" % TARGET)
    check("rc=2", rc == 2, rc)
    check("明写 unverifiable", "unverifiable" in out, out[-120:])

    print("\n二阶 B：行号超界 ⇒ 错地址")
    rc, out = run("%s:999999@%s" % (TARGET, blob))
    check("rc=20", rc == 20, rc)
    check("报 E_LINE_ABSENT（不许说成过时）", "E_LINE_ABSENT" in out, out[-120:])

    print("\n三阶 变异：把『没带 blob』当 ok ⇒ 反例 A 翻红")
    src = open(TOOL, encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-lineref-%d.py" % os.getpid())
    with open(mut, "w", encoding="utf-8") as f:
        f.write(src.replace('        print("  结论：**unverifiable**（没带 blob）—— 漂了的行号和没漂的，读起来一样")\n        return 2',
                            '        print("  结论：ok")\n        return 0', 1))
    try:
        rc, out = run("%s:1" % TARGET, tool=mut)
        check("变异体 rc=0 ⇒ 反例 A 会判失败（证明该断言有效）", rc == 0, rc)
    finally:
        os.remove(mut)

    print("\n判定：PASS=%d FAIL=%d" % (len(OKS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
