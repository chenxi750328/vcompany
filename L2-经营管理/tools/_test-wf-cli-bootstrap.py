#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-wf-cli-bootstrap.py — 判据：wf.py / wf-worker.py 必须自己找到 venv

要证的命题（块 C①）：
  ① 用**系统 python3** 调 `wf.py status` 不许 traceback ⇒ 自举到 venv 解释器后正常返回；
  ② venv 真缺失时给结构化错误 `E_VENV_MISSING` + rc=3（不是爆栈，也不是假装成功）；
  ③ 负控：关掉自举（WF_NO_BOOTSTRAP=1）⇒ 必然出现 ModuleNotFoundError
     —— 证明 ① 的绿是自举挣来的，不是这台机器本来就装好了 temporalio。

只读：不连引擎也能判（status 对不存在 id 返回结构化错误即可）。
用法：python3 tools/_test-wf-cli-bootstrap.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYS_PY = "/usr/bin/python3"
WF = os.path.join(ROOT, "tools/wf.py")
FAILS, CELLS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


def run(argv, extra_env=None):
    env = dict(os.environ)
    env.pop("WF_NO_BOOTSTRAP", None)
    env.pop("WF_VENV_PY", None)
    if extra_env:
        env.update(extra_env)
    p = subprocess.run([SYS_PY] + argv, capture_output=True, text=True, env=env,
                       cwd=ROOT, timeout=180)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def main():
    print("=" * 72)
    print("判据：wf.py 自举 venv（系统 python3 直接调不许炸）")
    print("=" * 72)

    rc1, out1 = run([WF, "status", "--id", "judge-nonexistent-bootstrap"])
    bad1 = "ModuleNotFoundError" in out1 or "Traceback" in out1
    cell("① 系统 python3 调 wf.py status ⇒ 无 traceback / 无 ModuleNotFoundError",
         not bad1 and rc1 in (0, 1, 2, 4), "rc=%d 输出=%s" % (rc1, out1.strip()[:100]))

    rc2, out2 = run([WF, "status", "--id", "judge-nonexistent-bootstrap"],
                    {"WF_VENV_PY": "/nonexistent/python"})
    cell("② venv 缺失 ⇒ 结构化 rc=3 + E_VENV_MISSING",
         rc2 == 3 and "E_VENV_MISSING" in out2, "rc=%d %s" % (rc2, out2.strip()[:110]))

    rc3, out3 = run([WF, "status", "--id", "judge-nonexistent-bootstrap"],
                    {"WF_NO_BOOTSTRAP": "1"})
    cell("③ 负控：关掉自举 ⇒ 必然 ModuleNotFoundError（绿是自举挣来的）",
         "ModuleNotFoundError" in out3, "rc=%d 命中=%s" % (rc3, "ModuleNotFoundError" in out3))

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
