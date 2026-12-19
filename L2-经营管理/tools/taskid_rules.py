#!/usr/bin/env python3
"""taskid_rules.py — task id 规范/存量标记的唯一判据（TSK-DEL-0450）

背景：存量 5 条 DEC id 含 `/` 或 `③`，路径拼接会出错。2026-11-22 裁定 grandfather：
不改名、不报错、只打标。本模块只提供判据，不写台账。

判据（与 task-register.py 3.65 一致）：
  规范 id：仅 [A-Za-z0-9._-]
  非规范 id：含 `/`、`③`、空格等其它字符
  已标记：legacy_nonstandard_id=true（新字段）或 id_legacy_malformed=true（2026-11-22 旧标）
"""
from __future__ import annotations

import re

# 与 task-register.py 的建单校验一致；注意 taskstore.safe_name 还允许 ':'，
# 但建单口径更严格，本模块按建单口径判「非规范」。
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
LEGACY_MARKER_FIELD = "legacy_nonstandard_id"


def is_nonstandard(task_id: str) -> bool:
    """id 含路径/全角等非 [A-Za-z0-9._-] 字符。"""
    return bool(task_id) and not SAFE_ID_RE.match(str(task_id))


def is_marked(row: dict) -> bool:
    """存量非规范 id 是否已按 grandfather 口径打标。"""
    return bool(row.get(LEGACY_MARKER_FIELD) or row.get("id_legacy_malformed"))


def bad_chars(task_id: str) -> list[str]:
    """返回 id 中不合规的字符（排序、去重）。"""
    return sorted({c for c in str(task_id or "") if not re.match(r"[A-Za-z0-9._-]", c)})
