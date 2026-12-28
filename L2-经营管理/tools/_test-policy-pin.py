#!/usr/bin/env python3
"""_policy-pin.py 的三阶自证：① 常态一致 ② 改动判据行 ⇒ 必须红 ③ 只改注释/空白 ⇒ 必须仍绿。"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "_policy-pin.py")
ok = fail = 0


def ck(name, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print("  ✅ %s  %s" % (name, detail))
    else:
        fail += 1
        print("  ❌ %s  %s" % (name, detail))


def run(env=None):
    r = subprocess.run([sys.executable, TOOL], capture_output=True, text=True, env=env)
    return r.returncode, r.stdout + r.stderr


def sandbox_copy():
    """把仓库里两个被测文件 + pin 复制到临时仓库，避免污染真件。"""
    d = tempfile.mkdtemp(prefix="pin-")
    for rel in ("tools/ag-chat.py", "tools/ag-chat-digest-flush.py", "config/policy-pins.json"):
        dst = os.path.join(d, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(os.path.join(ROOT, rel), dst)
    shutil.copy(TOOL, os.path.join(d, "tools", "_policy-pin.py"))
    return d


def main():
    rc, out = run()
    ck("①-1 常态：当前策略口径与 pin 一致（rc=0）", rc == 0, "rc=%d" % rc)

    d = sandbox_copy()
    try:
        # ② 负控一：改判据行（策略常量）⇒ 必须红
        p = os.path.join(d, "tools/ag-chat-digest-flush.py")
        s = io.open(p, encoding="utf-8").read()
        s2 = re.sub(r'CLAIM_TTL = int\(os\.environ\.get\("AG_CHAT_CLAIM_TTL"\) or \d+\)',
                    'CLAIM_TTL = int(os.environ.get("AG_CHAT_CLAIM_TTL") or 1)', s, count=1)
        ck("②-0 前置：确实改到了 CLAIM_TTL", s2 != s, "")
        io.open(p, "w", encoding="utf-8").write(s2)
        r = subprocess.run([sys.executable, os.path.join(d, "tools", "_policy-pin.py")],
                           capture_output=True, text=True)
        ck("②-1 改策略常量（TTL 900→1）⇒ 必须红（rc=3）", r.returncode == 3, "rc=%d" % r.returncode)
        ck("②-2 红的时候必须点名受影响的自证", "自证" in (r.stdout + r.stderr), "")

        # ③ 负控二：只改注释/空白/无关行 ⇒ 必须仍绿（否则闸门噪音大到没人跑）
        io.open(p, "w", encoding="utf-8").write(s.replace(
            "def compose(", "# 只加一行注释，不动行为\ndef compose(", 1))
        r2 = subprocess.run([sys.executable, os.path.join(d, "tools", "_policy-pin.py")],
                            capture_output=True, text=True)
        ck("③-1 只改注释 ⇒ 仍绿（rc=0）", r2.returncode == 0, "rc=%d" % r2.returncode)
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n判据：✅ %d ❌ %d" % (ok, fail))
    return 0 if fail == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
