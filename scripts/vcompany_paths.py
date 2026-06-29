#!/usr/bin/env python3
"""vcompany 仓库根路径 · 供 scripts/ 下模块统一引用（支持 worktree / systemd 部署）。"""
from __future__ import annotations

import os
from pathlib import Path


def vcompany_root() -> Path:
    env = os.environ.get("VCOMPANY_ROOT")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[1]


VC = vcompany_root()
