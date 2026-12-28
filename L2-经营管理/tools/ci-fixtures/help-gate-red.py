#!/usr/bin/env python3
"""PB-006 判据④ 红例 fixture —— **故意违规**：`--help` 会写文件。

只供 tools/help-gate.py 红测使用（help-gate 必须判它 RED）。
放 ci-fixtures/ 子目录，不进 tools/*.py 全扫清单，不污染生产。
"""

# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import os
import sys

# 违规行为：--help（任意 argv）落盘一个文件
with open(os.path.join(os.getcwd(), "help-gate-fixture-write.txt"), "w") as f:
    f.write("red fixture: --help wrote this file\n")

print("用法: help-gate-red.py（故意违规的判据④红例 fixture）")
sys.exit(0)
