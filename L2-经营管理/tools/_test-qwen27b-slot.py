#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-qwen27b-slot.py — 槽位判据自证（三阶：一阶坏实现必红 / 二阶真实现必绿 / 三阶负控）

被测口径：**并发是"同时在跑的会话数"，不是"AG 数"**。
同一 AG 的两个并发会话必须各占一槽；第三槽必须排队（超时 rc=1）。
"""
import json, os, shutil, subprocess, sys, tempfile

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qwen27b-slot.py")
fails = []

def run(tmp, *args, timeout=None):
    env = dict(os.environ, QW27B_SLOT_DIR=tmp)
    cmd = [sys.executable, TOOL] + list(args)
    if timeout is not None:
        cmd += ["--timeout", str(timeout)]
    p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=60)
    return p.returncode, p.stdout + p.stderr

def slot_count(tmp):
    return len([f for f in os.listdir(tmp) if f.endswith(".slot")])

def check(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + ("" if cond else f"   <<< {detail}"))
    if not cond:
        fails.append(name)

print("【一阶·坏实现对拍】复现旧的按-AG 口径（不传 --session），看它会不会漏记并发")
tmp = tempfile.mkdtemp(prefix="qws-old-")
try:
    # 旧口径：键只有 ag ⇒ 同 AG 的第二个并发会话 acquire 会命中同一槽位文件
    run(tmp, "acquire", "--ag", "agX")
    run(tmp, "acquire", "--ag", "agX")
    old_n = slot_count(tmp)
    check("坏实现只记 1 槽（证明旧口径对 2 个并发会话漏记 1 个）", old_n == 1,
          f"实际 {old_n} 槽")
    # 新口径：同样两个并发会话，带上 session 后必须各占一槽
    shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp, exist_ok=True)
    run(tmp, "acquire", "--ag", "agX", "--session", "s1")
    run(tmp, "acquire", "--ag", "agX", "--session", "s2")
    new_n = slot_count(tmp)
    check("真实现记 2 槽（同一对并发会话被正确计为 2）", new_n == 2, f"实际 {new_n} 槽")
    check("坏/真实现结果不同（判据不是恒真）", old_n != new_n, "两者相同 ⇒ 判据瞎")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\n【二阶·真实现必绿】")
tmp = tempfile.mkdtemp(prefix="qws-new-")
try:
    rc1, o1 = run(tmp, "acquire", "--ag", "agX", "--session", "s1")
    check("同一 AG 第一个会话拿到槽", rc1 == 0 and slot_count(tmp) == 1, o1.strip())

    rc2, o2 = run(tmp, "acquire", "--ag", "agX", "--session", "s2")
    check("同一 AG 第二个会话也拿到槽（并发按会话计）", rc2 == 0 and slot_count(tmp) == 2, o2.strip())

    rc3, o3 = run(tmp, "acquire", "--ag", "agX", "--session", "s3", timeout=3)
    check("第三槽被拒（满 2），超时 rc=1", rc3 == 1, f"rc={rc3} {o3.strip()[-120:]}")

    rc4, o4 = run(tmp, "acquire", "--ag", "agX", "--session", "s1")
    check("同 (ag,session) 重复 acquire 幂等，不增加槽", rc4 == 0 and slot_count(tmp) == 2, o4.strip())

    rc5, o5 = run(tmp, "release", "--ag", "agX", "--session", "s1")
    check("按会话释放只放一个", slot_count(tmp) == 1, o5.strip())

    rc6, o6 = run(tmp, "release", "--ag", "agX")
    check("不指定会话则释放该 AG 全部", slot_count(tmp) == 0, o6.strip())

    st_rc, st_out = run(tmp, "status")
    check("status 输出含会话标识", "QW27B 并发槽位: 0/2" in st_out, st_out.strip())
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\n【三阶·负控】查工具真的在跑（不是空转）")
tmp = tempfile.mkdtemp(prefix="qws-neg-")
try:
    rc, out = run(tmp, "acquire", "--ag", "agY", timeout=2)
    check("不传 --session 仍可用（兼容老调用）", rc == 0 and slot_count(tmp) == 1, out.strip())
    check("未传会话时给出提醒（不静默）", "未传 --session" in out, out.strip())
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
if fails:
    print(f"结论：✗ {len(fails)} 条不通过 → {fails}")
    sys.exit(1)
print("结论：✓ 全部通过（槽位已按会话计，并发 ≤2 的口径可机判）")
