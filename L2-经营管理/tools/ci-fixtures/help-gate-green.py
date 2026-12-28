#!/usr/bin/env python3
"""PB-006 判据④ 绿例 fixture —— **合规**：`--help` 只打印用法，零写。

只供 tools/help-gate.py 绿测使用（help-gate 必须判它 GREEN）。
"""
import sys

print("用法: help-gate-green.py")
print("说明: 判据④绿例 fixture，无任何副作用")
sys.exit(0)
