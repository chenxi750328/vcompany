#!/usr/bin/env python3
"""Backward-compat shim — 新代码请用 ag_loop_health_lib（role=vp）。"""
from __future__ import annotations

from ag_loop_health_lib import (  # noqa: F401
    build_loop_rearm_followup as _build,
    check_loop_health,
    is_loop_running,
    loop_health_snapshot,
    loop_rearm_needed as _rearm_needed,
    record_health,
    wake_unconsumed as _wake_unconsumed,
    write_arm,
)

_ROLE = "vp"


def wake_unconsumed() -> bool:
    return _wake_unconsumed(_ROLE)


def loop_rearm_needed(*, cfg: dict | None = None) -> bool:
    del cfg
    return _rearm_needed(_ROLE)


def build_loop_rearm_followup(*, has_wake: bool = False) -> str:
    return _build(_ROLE, has_wake=has_wake)
