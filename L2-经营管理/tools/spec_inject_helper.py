# -*- coding: utf-8 -*-
"""spec_inject_helper.py —— spec-sign 与 spec-inject 共用的等级判定（唯一实现，防两份漂移）。"""
from __future__ import annotations
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec_inject  # noqa: E402

level_of = spec_inject.level_of
is_effective = spec_inject.is_effective
LEVEL_TEXT = spec_inject.LEVEL_TEXT
