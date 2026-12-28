#!/usr/bin/env python3
"""并发写测试：验证 mem-write.py 的 flock 是否真的防覆盖。

A 组：20 进程 × 10 行，全部通过 mem-write.py（应 200 行，零丢失）
B 组：20 进程 × 10 行，裸 "读-改-写"（模拟现在的做法，预期会丢）
"""
import json
import os
import random
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest/tools/mem-write.py"
N_PROC = 20
N_LINES = 10


def run_group(label, use_tool):
    d = tempfile.mkdtemp(prefix="memtest-")
    target = os.path.join(d, "memory.md")
    open(target, "w").close()
    procs = []
    for p in range(N_PROC):
        if use_tool:
            code = (
                "import subprocess,sys\n"
                f"for i in range({N_LINES}):\n"
                f"    line = 'P{p}-L%02d ' % i + 'x'*40\n"
                f"    subprocess.run(['python3','{BASE}','--file','{target}','--append','--text',line],check=True,capture_output=True)\n"
            )
        else:
            code = (
                "import time\n"
                f"for i in range({N_LINES}):\n"
                f"    line = 'P{p}-L%02d ' % i + 'x'*40\n"
                f"    old = ''\n"
                f"    try: old = open('{target}').read()\n"
                f"    except FileNotFoundError: pass\n"
                f"    time.sleep(0.001)\n"
                f"    open('{target}','w').write(old + line + '\\n')\n"
            )
        procs.append(subprocess.Popen([sys.executable, "-c", code]))
    for pr in procs:
        pr.wait()

    lines = [l for l in open(target).read().splitlines() if l.strip()]
    expect = N_PROC * N_LINES
    lost = expect - len(lines)
    print(f"{label}: 期望 {expect} 行，实际 {len(lines)} 行，丢失 {lost} 行 → {'PASS' if lost == 0 else 'FAIL'}")
    return lost


print("== A 组：走 mem-write.py（flock + 原子替换）==")
a = run_group("A", True)
print("\n== B 组：裸读-改-写（现状）==")
b = run_group("B", False)

print("\n结论：", "flock 有效" if a == 0 and b > 0 else ("两组都没丢，本机竞争不明显" if a == 0 and b == 0 else "锁没起作用，需要复查"))
