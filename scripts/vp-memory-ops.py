#!/usr/bin/env python3
"""兼容别名 → scripts/ag-memory-ops.py（deprecated: vp-memory-ops）。"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

_TARGET = Path(__file__).resolve().parent / "ag-memory-ops.py"
sys.argv[0] = str(_TARGET)
runpy.run_path(str(_TARGET), run_name="__main__")
