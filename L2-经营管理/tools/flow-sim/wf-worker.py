#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wf-worker.py — 薄壳：真正的实现在 wf_worker.py（模块名不能带连字符，否则 wf.py 无法 import）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wf_worker  # noqa: E402

if __name__ == "__main__":
    wf_worker.main()
