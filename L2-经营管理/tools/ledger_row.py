#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ledger_row.py — shared correction-metadata sanitizer for task-registry.jsonl

Two data styles exist (see TSK-DEL-0432 design):
  A. Legacy: entry['correction'] = dict({"reason","corrected_ts","corrected_by":...})
  B. A-prime:  entry['correction'] = "ts_restored"  with three sibling top-level fields
           entry['corrected_at'], entry['corrected_by'], entry['correction_reason']

The guard: non-correction rows must NEVER carry any of the four correction fields
unless they are a genuine correction row. Genuine correction rows must carry all four
with truthy `corrected_at`.

This module provides CORRECTION_FIELDS and sanitize_row() so the three writers
(task-sign, task-amend, task-update) all use the same logic — one source of truth.
"""
CORRECTION_FIELDS = ("correction", "corrected_at", "corrected_by", "correction_reason")


# ---------------------------------------------------------------------------
# TSK-DEL-0479：change_history 形状校验（一处实现，两条写路径共用）
#
# 背景：0468 用例② 实测 —— task-register.py 把外部 `change_history` **原样透传**
# 落盘（validate() 不校验形状），缺 ts/action 的记录也能进台账；追加原语
# task-update.append_row() 同样无内容校验。台账里连"这条什么时候、做了什么"
# 都没有的记录，事后无法追责，也无法按时间重放。
#
# 口径（为何 action 用"非空串"而不是枚举）：
#   台账现存 action 取值 40+ 种且高度自由（assign / ruled / backfill-created_ts-B /
#   humanize_restage / restore-fields-after-partial-row …），另有 3527 条历史记录
#   根本没有 action 键（老格式 {from,to,ts,by,reason}）。定枚举只会把历史形状当
#   非法值拒掉，所以校验"非空串"，把闭集留给将来真要收敛时再议。
#
# 只校验**本次追加**的条目：台账是 append-only，历史行的形状不改、不重写、
# 不因新门禁而失效（0526 类"补记"动作也要能过）。
# ---------------------------------------------------------------------------

import datetime as _dt


class LedgerShapeError(Exception):
    """台账行形状非法 —— 写入方必须拒写（rc≠0 / 台账零新增）。"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def is_iso8601(value):
    """ts 必须是带时刻的 ISO8601（接受 +08:00 / Z / 微秒 / 空格分隔）。"""
    if not isinstance(value, str) or not value.strip():
        return False
    s = value.strip()
    if "T" not in s and " " not in s:
        return False  # 只有日期没有时刻 ⇒ 重放时无法定序
    s = s.replace("Z", "+00:00")
    try:
        _dt.datetime.fromisoformat(s)
        return True
    except ValueError:
        return False


def validate_history_entries(entries, where="change_history"):
    """校验 change_history 条目形状，返回错误列表（空=通过）。

    每条必须是对象，且：
      ts     —— 必填，ISO8601 带时刻
      action —— 必填，非空字符串
    """
    errors = []
    if entries is None:
        return errors
    if not isinstance(entries, list):
        return ["%s 必须是数组，实际是 %s" % (where, type(entries).__name__)]
    for i, entry in enumerate(entries):
        pos = "%s[%d]" % (where, i)
        if not isinstance(entry, dict):
            errors.append("E_HISTORY_SHAPE: %s 必须是对象，实际是 %s" % (pos, type(entry).__name__))
            continue
        if "ts" not in entry:
            errors.append("E_HISTORY_SHAPE: %s 缺 ts（变更时间）" % pos)
        elif not is_iso8601(entry.get("ts")):
            errors.append("E_HISTORY_SHAPE: %s.ts 不是 ISO8601 带时刻格式：%r" % (pos, entry.get("ts")))
        if "action" not in entry:
            errors.append("E_HISTORY_SHAPE: %s 缺 action（做了什么）" % pos)
        elif not isinstance(entry.get("action"), str) or not entry.get("action").strip():
            errors.append("E_HISTORY_SHAPE: %s.action 必须是非空字符串：%r" % (pos, entry.get("action")))
    return errors


def _is_correction_entry(row):
    """Check if a row looks like a genuine correction entry (has correction + all 4 fields)."""
    c = row.get("correction")
    if not c:
        return False
    # Legacy: correction is dict with reason+corrected_ts+corrected_by
    if isinstance(c, dict):
        return all(k in c for k in ("reason", "corrected_ts", "corrected_by"))
    # A-prime: correction is "ts_restored" and three sibling top-level fields exist
    if isinstance(c, str) and c == "ts_restored":
        return all(k in row for k in ("corrected_at", "corrected_by", "correction_reason"))
    return False


def sanitize_row(row, is_correction=None):
    """Strip correction metadata from non-correction rows.

    Args:
        row: dict representing a task-registry row
        is_correction: optional boolean override. If None, auto-detect from row content.

    Returns:
        New dict with correction fields removed if not a genuine correction entry.
    """
    result = dict(row)  # shallow copy, safe since we rebind top-level keys below

    # Auto-detect: if row has correction fields but isn't a genuine correction entry,
    # strip them (this catches the dict(cur) inheritance bug).
    if is_correction is None:
        is_correction = _is_correction_entry(result)

    if not is_correction:
        # Strip all four correction fields for normal/non-correction rows
        for f in CORRECTION_FIELDS:
            result.pop(f, None)
        # Also remove legacy top-level siblings that belong to A-prime style
        result.pop("corrected_at", None)
        result.pop("corrected_by", None)
        result.pop("correction_reason", None)

    # 顶层 action 是「该行写入器」的标注（sign_verdict / note / status_fix …），
    # 不是任务状态字段；全量重写（dict(cur) 继承）不得把上一行写入器的 action
    # 带到新行 —— 否则 row 命名空间事前门（ledger-action-contract.py，row 域只声明
    # sign_verdict）会拒写，任何最后一行带顶层 action 的任务都流不动。
    # 与上方 correction 字段同一类 dict(cur) 继承 bug，同处剥离。
    # 四个调用写入器（task-update / task-sign / task-amend / task-set-stage）
    # 都不自写顶层 action（task-update 注释 L696「本工具不写顶层 action」），
    # 剥离继承值不影响它们；auto-president-todo（sign_verdict 写入方）不经本函数。
    result.pop("action", None)

    return result