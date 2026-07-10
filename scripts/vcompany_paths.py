#!/usr/bin/env python3
"""vcompany 路径解析 · 代码根 vs 用户数据根（安装配置）。"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path


def vcompany_root() -> Path:
    env = os.environ.get("VCOMPANY_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parents[1]


def _expand_profile_value(raw: str) -> str:
    root = str(vcompany_root())

    def repl(m: re.Match[str]) -> str:
        key = m.group(1)
        if key == "VCOMPANY_ROOT":
            return root
        return os.environ.get(key, m.group(0))

    return re.sub(r"\$\{([A-Z0-9_]+)\}", repl, raw)


def load_deploy_profile() -> dict:
    """读 VCOMPANY_PROFILE 指向的 deploy profile；无则 {}。"""
    path = (os.environ.get("VCOMPANY_PROFILE") or os.environ.get("VCOMPANY_DEPLOY_PROFILE") or "").strip()
    if not path:
        return {}
    fp = Path(path).expanduser()
    if not fp.is_file():
        return {"_error": f"profile not found: {fp}"}
    try:
        data = json.loads(fp.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return {"_error": str(e)}
    if isinstance(data.get("dataRoot"), str):
        data["dataRoot"] = _expand_profile_value(data["dataRoot"])
    if isinstance(data.get("codeRoot"), str) and data["codeRoot"]:
        data["codeRoot"] = _expand_profile_value(data["codeRoot"])
    return data


def data_root() -> Path:
    """用户数据根：VCOMPANY_DATA_ROOT > profile.dataRoot > VC/data。"""
    env = os.environ.get("VCOMPANY_DATA_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    prof = load_deploy_profile()
    dr = prof.get("dataRoot")
    if dr:
        return Path(str(dr)).expanduser().resolve()
    return (vcompany_root() / "data").resolve()


def bootstrap_deploy_env() -> dict:
    """进程启动：从 deploy profile 写入 env，须在绑定 data 路径的模块 import 之前调用。"""
    profile = load_deploy_profile()
    if not os.environ.get("VCOMPANY_DATA_ROOT"):
        dr = profile.get("dataRoot")
        if dr:
            os.environ["VCOMPANY_DATA_ROOT"] = str(Path(str(dr)).expanduser().resolve())
    if not os.environ.get("VCOMPANY_ROOT"):
        cr = profile.get("codeRoot")
        if cr:
            os.environ["VCOMPANY_ROOT"] = str(Path(str(cr)).expanduser().resolve())
    return {
        "profileId": profile.get("profileId"),
        "dataRoot": str(data_root()),
        "codeRoot": str(vcompany_root()),
        "profileError": profile.get("_error"),
    }


VC = vcompany_root()
DATA = data_root()
