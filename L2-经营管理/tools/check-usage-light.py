#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用量灯检测。红灯退出 1。不由 CI 计入失败（总裁 2026-12-13：用量看板不是代码门禁）。"""
import json
import sys

path = sys.argv[1] if len(sys.argv) > 1 else "/home/cx/dptest/reviews-site/data/usage-lights.json"
try:
    d = json.load(open(path, encoding="utf-8"))
except FileNotFoundError:
    print("用量灯文件不存在，跳过")
    sys.exit(0)
q = d.get("advanced_quota") or {}
if q.get("level") == "red":
    print("高级模型日额度超限: %s / 上限 %s" % (format(q.get("tokens_est", 0), ","), format(q.get("cap", 0), ",")))
    sys.exit(1)
red = [a.get("name") for a in d.get("agents") or [] if a.get("level") == "red"]
if red:
    print("红灯会话:", red)
    sys.exit(1)
print("用量灯无红灯")
sys.exit(0)
