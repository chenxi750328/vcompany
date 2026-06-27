#!/usr/bin/env python3
"""ag-bridge 配置真源 — 架构元素 file-bridge / trigger-plane（非 VP 业务）。"""
from __future__ import annotations

import json
from pathlib import Path

VC = Path("/home/cx/vcompany")
CANONICAL = VC / "data" / "ag-bridge-config.json"
LEGACY = VC / "data" / "vp-bridge-config.json"


def bridge_config_path() -> Path:
    if CANONICAL.is_file():
        return CANONICAL
    return LEGACY


def load_bridge_config() -> dict:
    path = bridge_config_path()
    if not path.is_file():
        return {"channels": {}}
    return json.loads(path.read_text(encoding="utf-8"))
