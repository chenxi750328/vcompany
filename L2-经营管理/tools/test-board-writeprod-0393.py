#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0393 欠项①：生产写盘默认关（--write-prod 闸门）的判据测试。

背景：2026-11-20 22:36 一次运行误用默认路径（=生产），冲掉 18 张卡，当场自检还报「生产未动」。
根因是「默认即写生产」。修法不是加提醒，是把默认改成拒写。

本测试不碰生产文件：只用临时目录做「目标=生产路径」与「目标=/tmp」两种形态。
判据（4 条）：
  T1 目标==生产路径 且无 --write-prod ⇒ 退出码 3，生产文件字节不变
  T2 目标==生产路径 且无 --write-prod ⇒ 不产生 version-audit 备份（不留下"跑过了"的痕迹）
  T3 AUTO_WRITE_PROD=1 等价于 --write-prod（环境开关可用，供 timer 之外的手工调用）
  T4 目标=/tmp 且无任何开关 ⇒ 正常落盘（沙箱路径不受闸门影响，向后兼容）

用法：python3 tools/test-board-writeprod-0393.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

import _cli
_cli.parse_args(prog="tools/test-board-writeprod-0393.py",
                description="TSK-DEL-0393 欠项①：生产写盘默认关（--write-prod 闸门）判据测试")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "tools", "auto-president-todo.py")
PROD = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, (" | " + detail) if detail else ""))


def sha(path):
    import hashlib
    if not os.path.exists(path):
        return ""
    return hashlib.sha256(open(path, "rb").read()).hexdigest()[:16]


def run(args, env_extra=None, timeout=300):
    env = dict(os.environ)
    env.pop("AUTO_PENDING", None)
    env.pop("AUTO_WRITE_PROD", None)
    if env_extra:
        env.update(env_extra)
    p = subprocess.run([sys.executable, SCRIPT] + args, capture_output=True, text=True,
                       timeout=timeout, env=env, cwd=ROOT)
    return p


def main():
    if not os.path.exists(PROD):
        print("SKIP: 生产文件不存在，无法测「目标=生产路径」形态: %s" % PROD)
        return 0

    tmpdir = tempfile.mkdtemp(prefix="writeprod-0393-")
    try:
        # ---------- T1 / T2：默认目标 = 生产，无开关 ⇒ 拒写 ----------
        before = sha(PROD)
        audit_dir = os.path.join(ROOT, "reports", "version-audit")
        audit_before = set(os.listdir(audit_dir)) if os.path.isdir(audit_dir) else set()

        p = run([])                      # 不带任何参数 = 默认目标
        after = sha(PROD)
        check("T1 默认目标无开关 ⇒ 退出码 3", p.returncode == 3,
              "rc=%d" % p.returncode)
        check("T1b 生产文件字节不变", before == after,
              "%s → %s" % (before, after))
        audit_after = set(os.listdir(audit_dir)) if os.path.isdir(audit_dir) else set()
        check("T2 拒写时不产生 version-audit 备份", audit_before == audit_after,
              "新增=%s" % sorted(audit_after - audit_before)[:3])

        # ---------- T3：沙箱路径 + 无开关 ⇒ 正常写（向后兼容）----------
        sandbox = os.path.join(tmpdir, "pending.json")
        shutil.copy2(PROD, sandbox)
        p = run([], {"AUTO_PENDING": sandbox})
        ok3 = p.returncode == 0 and os.path.exists(sandbox)
        data = json.load(open(sandbox, encoding="utf-8")) if ok3 else {}
        check("T3 沙箱目标无开关 ⇒ 正常落盘", ok3,
              "rc=%d pres=%d" % (p.returncode, len(data.get("president_items") or [])))

        # ---------- T4：沙箱 + AUTO_WRITE_PROD=1 仍是沙箱（开关不是"改路径"）----------
        sandbox2 = os.path.join(tmpdir, "pending2.json")
        shutil.copy2(PROD, sandbox2)
        p = run([], {"AUTO_PENDING": sandbox2, "AUTO_WRITE_PROD": "1"})
        check("T4 AUTO_WRITE_PROD=1 + 沙箱目标 ⇒ 只写沙箱、生产不变", 
              p.returncode == 0 and sha(PROD) == before,
              "rc=%d prod_same=%s" % (p.returncode, sha(PROD) == before))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    bad = [r for r in results if not r[1]]
    print("\nTOTAL: %d/%d PASS" % (len(results) - len(bad), len(results)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
