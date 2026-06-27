#!/usr/bin/env python3
"""VP 记忆整理 · 薄封装 human-vp → ag_memory_consolidate_lib。"""
from __future__ import annotations

from typing import Any

from ag_memory_consolidate_lib import (  # noqa: F401
    build_member_cfg,
    load_cerebellum_config,
    memory_consolidate_cfg,
    read_current_identity,
    resolve_member_id,
    tick_memory_consolidate as _tick_ag,
)

VP_MEMBER = "human-vp"


def memory_consolidate_cfg(root=None):  # noqa: ARG001 — compat
    return build_member_cfg(VP_MEMBER)


def tick_memory_consolidate(
    *,
    if_stale: bool = False,
    force: bool = False,
    dry_run: bool = False,
    trigger: str = "manual",
) -> dict[str, Any]:
    return _tick_ag(
        member_id=VP_MEMBER,
        if_stale=if_stale,
        force=force,
        dry_run=dry_run,
        trigger=trigger,
    )
