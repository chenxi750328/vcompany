#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0451：小脑升级链两道闸（纯函数 + 显式副作用入口）。

第一道：升级前查台账**最新**状态/period。terminal 状态或 period 为空 ⇒ skip，不产生台面卡。
第二道：bug / 裁决二分。显式 bug 元数据或 bug 症状 ⇒ 先建 bug 单，不进总裁台。

本模块不做 IO 决策（除了 precheck 读 registry / create_bug_task 调建单工具），
便于 cerebellum 单测注入临时 registry。
"""
from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import sys

ROOT = "/home/cx/dptest"
# 2026-11-29：canceled/cancelled 并存 ⇒ 两个都进终态集（否则 6 行被当成未终结）
TERMINAL_STATUS = frozenset({"closed", "done", "executed", "rejected", "canceled", "cancelled", "verified"})
ACTIVE_STATUS = frozenset({"open", "proposed", "pending", "pending_dispatch", "dispatched",
                          "ready", "accepted", "in_progress", "blocked"})
BUG_SUBTYPE_RE = re.compile(r"(^|[-_])(BUG|BUGFIX|DEFECT|DEF-FIX)([-_]|$)", re.I)
BUG_SYMPTOM_RE = re.compile(r"无回执|数据不一致|字段缺失|计数不符|用例数不符|台账不一致")


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec="seconds")


def registry_path() -> str:
    return os.environ.get("WAKE_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")


def latest_row(task_id: str, path: str | None = None) -> dict:
    """按 id 取最新行；读不到返回空 dict（不抛，升级链是后台任务）。"""
    p = path or registry_path()
    cur = {}
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                if row.get("id") == task_id:
                    cur = row
    except Exception:
        return {}
    return cur


def _period_empty(v) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return v.strip().lower() in ("", "none", "null", "0")
    if isinstance(v, (int, float)):
        return v <= 0
    return False


def detect_bug(row: dict) -> tuple[bool, str]:
    """只认显式 bug 元数据 / bug 症状字段，避免把普通“未执行”误判成 bug。

    普通 wake 的 no-receipt 是执行问题，T2 要求仍走升级；只有任务自身
    `is_bug/bug_ref/bug_symptom` 或 DEFECT/BUG 子类型才走 bug 分流。
    """
    if not isinstance(row, dict):
        return False, ""
    if row.get("is_bug") is True or row.get("bug") is True:
        return True, "is_bug=true"
    if row.get("bug_ref") or row.get("bug_task_id"):
        return True, "bug_ref=%s" % (row.get("bug_ref") or row.get("bug_task_id"))
    st = str(row.get("sub_type") or "")
    if st and BUG_SUBTYPE_RE.search(st):
        return True, "sub_type=%s" % st
    cat = str(row.get("category") or "")
    if re.search(r"BUG|DEFECT", cat, re.I):
        return True, "category=%s" % cat
    for f in ("bug_symptom", "defect_symptom", "last_error"):
        v = str(row.get(f) or "")
        if v and BUG_SYMPTOM_RE.search(v):
            return True, "%s=%s" % (f, v[:80])
    return False, ""


def precheck(task_id: str, row: dict | None = None, path: str | None = None) -> dict:
    """返回 {ok, action, reason, status, period, kind, bug_reason}。

    action=escalate 允许上台；action=skip 不产生台面卡；action=bug 先建 bug 单。
    兼容单元测试：row 不含 status/period 时视为“无台账上下文”，放行走升级。
    """
    row = row or {}
    if "status" not in row and "period" not in row:
        return {"ok": True, "action": "escalate", "reason": "no_row_context",
                "status": row.get("status"), "period": row.get("period"), "kind": "ruling", "bug_reason": ""}
    latest = latest_row(task_id, path) or row
    status = str(latest.get("status") or row.get("status") or "").strip().lower()
    period = latest.get("period", row.get("period"))
    base = {"status": status, "period": period, "kind": "ruling", "bug_reason": ""}

    if status in TERMINAL_STATUS or _period_empty(period):
        why = "status=%s" % (status or "?")
        if _period_empty(period):
            why += ", period 为空"
        return {**base, "ok": False, "action": "skip", "reason": "task_terminal", "detail": why}
    if status not in ACTIVE_STATUS:
        return {**base, "ok": False, "action": "skip", "reason": "task_inactive",
                "detail": "status=%s 不在可升级状态" % (status or "?")}

    is_bug, why = detect_bug(latest)
    if is_bug:
        return {**base, "ok": False, "action": "bug", "reason": "bug_not_ruling",
                "kind": "bug", "bug_reason": why}
    return {**base, "ok": True, "action": "escalate", "reason": "ok"}


# TSK-DEL-0589 AC③(c)：归属未知不许猜人。原写法是 `owner_seat or src.owner_seat or "chenxiaojiu"`，
# 把「谁都不知道」直接写成 VP 席 —— 与 task-sign.py:536 的 E_DISPATCHER_FREE_TEXT 同一类错：
# 两种相反的处境（没登记 / 不是 ag id）被同一个默认值抹平成「就是陈小九」。
# 收口为三态，且**不新增解析语义**：只要合 ag id 字符集就算 resolved，不做别名猜测。
# 归属未知时用 task-register 的保留字 owner_unresolved + owner_is_default=true
# （TSK-DEC-0685 AC④）：空 owner_seat 会被 §3.6 直接拒单 ⇒ 那样会吞掉 bug 单，比写错人更糟。
OWNER_SEAT_STATES = ("resolved", "unresolved", "free_text")
_OWNER_UNRESOLVED = "owner_unresolved"
# 与 task-register.py:75 同名同义（占位符 = 「没写」，不是「写了个人」）。
# 不 import 那个模块：它是 CLI 入口，import 会带上半屏副作用。
_PLACEHOLDERS = {"", "-", "—", "无", "n/a", "na", "none", "null", "todo", "tbd", "待定", "空"}


def resolve_owner_seat(latest: dict, source_row: dict | None = None) -> tuple[str, str, str]:
    """返回 (owner_seat, owner_seat_state, owner_seat_raw)。

    resolved   —— 合法 ag id 写法，原样照用（latest 优先，其次 source_row）
    unresolved —— 两处都没有/都是占位符 ⇒ owner_unresolved，raw 为空
    free_text  —— 有值但不是 ag id 写法（中文/括号/多人拼接）⇒ 原文进 raw 留证，绝不替换成某人
    """
    src = source_row or {}
    raw = str(latest.get("owner_seat") or src.get("owner_seat") or "").strip()
    if raw.lower() in _PLACEHOLDERS:
        return _OWNER_UNRESOLVED, "unresolved", ""
    if re.fullmatch(r"[A-Za-z0-9._+-]+", raw):
        return raw, "resolved", raw
    return _OWNER_UNRESOLVED, "free_text", raw


def create_bug_task(task_id: str, latest: dict, source_row: dict | None = None) -> dict:
    """按 bug 分流建单（dedup_key 固定 ⇒ 同一任务不会重复建）。失败返回 {ok:false}。"""
    if os.environ.get("CER_ESCALATE_BUG_AUTOCREATE", "1") != "1":
        return {"ok": False, "reason": "autocreate_disabled"}
    src = source_row or {}
    owner, owner_state, owner_raw = resolve_owner_seat(latest, src)
    title = "[BUG] 小脑升级前发现机制缺陷：%s" % (str(latest.get("title") or task_id)[:80])
    symptom = latest.get("bug_symptom") or latest.get("defect_symptom") or latest.get("last_error") or ""
    payload = {
        "category": "DEL", "sub_type": "DEL-FIX", "severity": "P1",
        "title": title, "dedup_key": "ESC-BUG-%s" % task_id,
        "origin": "cerebellum", "channel": "watchdog",
        "dispatcher": "cerebellum (小脑)", "owner_seat": owner, "stage": "开发",
        # ★ TSK-DEL-0589 AC③(c)：三态随单落盘 —— 只写 owner_unresolved 而不写原因，
        # 下游读到的还是「没有主人」，与「字段漏写」同形（第 7 类：兜底吃掉错误路径）。
        "owner_seat_state": owner_state,
        **({"owner_seat_raw": owner_raw} if owner_state != "resolved" and owner_raw else {}),
        **({"owner_is_default": True} if owner_state != "resolved" else {}),
        "background": "小脑升级链在升级前自检命中了 bug 分类：%s。按 2026-11-23 总裁口径"
                      "「如果是 bug 就解决，不进总裁台」先建 bug 单。" % (symptom or latest.get("bug_reason") or "显式 bug 元数据"),
        "acceptance_criteria": "复现该机制缺陷并附证据；修复后被升级任务不再因同一原因失败或误升级；"
                               "回归 python3 tools/test-escalation-gate-0451.py 全绿。",
    }
    cmd = [sys.executable, os.path.join(ROOT, "tools", "task-register.py"), "--json", json.dumps(payload, ensure_ascii=False)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        out = (r.stdout or "").strip().splitlines()
        data = json.loads(out[-1]) if out else {}
    except Exception as e:
        return {"ok": False, "reason": "register_exception:%s" % e}
    if r.returncode == 0 and (data.get("success") is True or data.get("id")):
        return {"ok": True, "id": data.get("id") or data.get("task_id"), "raw": data}
    return {"ok": False, "reason": "register_rc=%s" % r.returncode, "raw": data}
