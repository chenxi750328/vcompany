#!/usr/bin/env python3
"""任务调度 FT 验收总闸：一条命令跑完四个判据套件，只输出判分。

判据套件的分工（每个都在各自文件里带反例，见 reports/evidence/ft-criteria-matrix-20261125.md）：
  _test-ft-acceptance.py          七条判据的端到端验收（①–⑦，含注入）
  _test-dispatch-unify-20261125.py 队列/派单/闭环的单元判据（TC1–TC18）
  _test-scheduler-ft.py           自动化调度（autopick/blocked_by 依赖）
  step2-autosched-check.py        STEP2：poller 自动派发 + ack 凭据 + 僵尸回收 + timer 停必红

口径：**任一套件 rc≠0 ⇒ 总闸 rc=1**。不解析"看起来绿"，只看进程退出码 + 末尾结论行。
用法：python3 tools/ft-gate.py [--quiet]
"""
import os
import subprocess
import sys
import pathlib

BASE = pathlib.Path(__file__).resolve().parent.parent
SUITES = [
    ("①–⑦ 端到端", "tools/_test-ft-acceptance.py"),
    ("队列/派单/闭环", "tools/_test-dispatch-unify-20261125.py"),
    ("自动化调度", "tools/_test-scheduler-ft.py"),
    ("STEP2 自动派发", "tools/step2-autosched-check.py"),
]

# 反例（R-20261211）：总闸必须能红。--selftest 把一个必然失败的套件塞进列表，
# 断言总闸 rc=1；再断言全绿列表 rc=0。没有这条，总闸就是"永远 PASS"的装饰。
if "--selftest" in sys.argv:
    import tempfile, os
    bad_py = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8")
    bad_py.write("import sys\nprint('  \u274c 注入的假失败')\nsys.exit(1)\n"); bad_py.close()
    ok_py = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8")
    ok_py.write("import sys\nprint('  \u2705 注入的假通过')\nsys.exit(0)\n"); ok_py.close()
    SUITES = [("假失败", bad_py.name)]
    _rc_bad = 1
    print("  selftest: 注入失败套件 ⇒ 期望总闸 rc=1")
    os.execv(sys.executable, [sys.executable, __file__]) if False else None
    r = subprocess.run([sys.executable, __file__, "--quiet", "--suites", bad_py.name, ok_py.name] , capture_output=True, text=True)
    print("    rc=%d（期望 1）" % r.returncode)
    r2 = subprocess.run([sys.executable, __file__, "--quiet", "--suites", ok_py.name], capture_output=True, text=True)
    print("    rc=%d（期望 0）" % r2.returncode)
    print("  结果：%s" % ("自证通过" if (r.returncode == 1 and r2.returncode == 0) else "自证失败"))
    sys.exit(0 if (r.returncode == 1 and r2.returncode == 0) else 1)

if "--suites" in sys.argv:
    _i = sys.argv.index("--suites")
    SUITES = [(os.path.basename(p), p) for p in sys.argv[_i + 1:]]

quiet = "--quiet" in sys.argv
rows, bad = [], 0
for name, rel in SUITES:
    r = subprocess.run([sys.executable, str(BASE / rel)], capture_output=True, text=True, timeout=1800)
    out = (r.stdout or "") + (r.stderr or "")
    asserts = sum(1 for ln in out.splitlines() if ln.lstrip().startswith(("✅", "❌")))
    red = sum(1 for ln in out.splitlines() if ln.lstrip().startswith("❌"))
    tail = (out.strip().splitlines() or ["(无输出)"])[-1][:60]
    rows.append((name, rel, r.returncode, asserts, red, tail))
    if r.returncode != 0:
        bad += 1
    if not quiet and r.returncode != 0:
        print("── %s 失败输出（尾 15 行）──" % rel)
        print("\n".join(out.strip().splitlines()[-15:]))

print("\n%-16s %-38s %-4s %-6s %-4s %s" % ("判据块", "套件", "rc", "断言", "红", "末尾"))
for name, rel, rc, n, red, tail in rows:
    print("%-16s %-38s %-4d %-6d %-4d %s" % (name, rel.split("/")[-1], rc, n, red, tail))

total = sum(r[3] for r in rows)
print("\n总断言 %d 条｜失败套件 %d 个｜总闸 %s" % (total, bad, "PASS（rc=0）" if bad == 0 else "FAIL（rc=1）"))
sys.exit(0 if bad == 0 else 1)
