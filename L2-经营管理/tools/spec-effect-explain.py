#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CLI 壳：真正的实现只有一份 tools/spec_effect_explain.py（模块名不能带连字符才能被 serve.py import）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec_effect_explain as impl  # noqa: E402

if __name__ == "__main__":
    sys.exit(impl.main())
