#!/usr/bin/env python3
"""定时跑策略指纹并把结果落台账（算出来不印 = 不存在）。rc 透传 _policy-pin.py。"""

# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import datetime
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "reports", "policy-pin.jsonl")


def main():
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "_policy-pin.py")],
                       capture_output=True, text=True)
    tail = ((r.stdout or "").strip().splitlines() or [""])[-1]
    with open(OUT, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                            "rc": r.returncode, "line": tail}, ensure_ascii=False) + "\n")
    print(tail)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
