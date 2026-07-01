#!/usr/bin/env python3
"""dispatcher 元素 · inbox 判定与 task_id 卫生（INV-1 · C-07）。"""
from __future__ import annotations

from pathlib import Path

from vcompany_paths import VC


def sanitize_task_id(task_id: str) -> str:
    raw = (task_id or "").strip()
    if not raw or ".." in raw or "/" in raw or "\\" in raw:
        raise ValueError(f"invalid_task_id:{task_id!r}")
    return raw


def inbox_path_exists(rel_path: str | None) -> bool:
    if not rel_path:
        return False
    p = Path(rel_path)
    if not p.is_absolute():
        p = VC / p
    try:
        return p.is_file() and p.resolve().is_relative_to(VC.resolve())
    except (ValueError, OSError):
        return False


def dispatch_effective(ent: dict) -> bool:
    """dispatch 成功 = ok 或 inbox 文件已落盘（C-07 spawn 失败不算 dispatch 失败）。"""
    if not ent.get("dispatchTaskId"):
        return False
    dr = ent.get("dispatchResult") or {}
    if dr.get("ok"):
        return True
    return inbox_path_exists(dr.get("path"))


def repair_dispatch_result(ent: dict) -> bool:
    """旧 tick 写 ok:false 但 inbox 已存在 → 修正 dispatchResult.ok。"""
    if not ent.get("dispatchTaskId"):
        return False
    dr = ent.setdefault("dispatchResult", {})
    if dr.get("ok"):
        return False
    if inbox_path_exists(dr.get("path")):
        dr["ok"] = True
        dr["repairedAt"] = "inbox_exists"
        if dr.get("primaryError") == "timed out":
            dr["spawnNote"] = "legacy spawn timeout; inbox is data-plane truth"
        return True
    return False
