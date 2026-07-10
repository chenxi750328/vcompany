#!/usr/bin/env python3
"""ag-bridge 配置真源 — 架构元素 file-bridge / trigger-plane（非 VP 业务）。"""
from __future__ import annotations

import json
from pathlib import Path

from vcompany_paths import data_root


def bridge_config_path() -> Path:
    dr = data_root()
    canonical = dr / "ag-bridge-config.json"
    legacy = dr / "vp-bridge-config.json"
    if canonical.is_file():
        return canonical
    return legacy


def load_bridge_config() -> dict:
    path = bridge_config_path()
    if not path.is_file():
        return {"channels": {}}
    return json.loads(path.read_text(encoding="utf-8"))
