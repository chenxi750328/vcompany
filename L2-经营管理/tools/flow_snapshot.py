#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow_snapshot.py —— 读 `config/flow/templates.json` 之前的**统一闸门**（可 import，不是命令行工具）

为什么单独一件：接线点有 7 个。如果每个工具各写一份判定，就是第二次「同一件事两份实现」——
今晚我已经因为"复制解析"踩过一次（把契约件源码里的字面量当成声明键）。
⇒ 实现只有一处：`tools/snapshot-freshness.py`；本件只是它的 importable 外壳。

用法（每个读快照的工具在 load 前调一次）：
    from flow_snapshot import require_fresh
    ok, msg = require_fresh()          # ok=False 时 *必须* 不进业务逻辑
    if not ok:
        print(msg); return 22           # ★ 22 = snapshot_stale，与 §四 的 rc 码表一致

★ 判据形态（VP 2026-11-30T12:56 / AC⑦）：
  不新鲜 ⇒ rc=22 并输出 `snapshot_stale`；**不得照读**，也不得回落成"空表继续跑"
  （旧写法 `except Exception: tpls = {}` 是"沉默的 0"：读不到与读错了同形）。
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_IMPL = os.path.join(ROOT, "tools/snapshot-freshness.py")
_cache = None


def _impl():
    global _cache
    if _cache is None:
        spec = importlib.util.spec_from_file_location("snapshot_freshness_impl", _IMPL)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _cache = m
    return _cache


def check(snap=None, root=None):
    """返回 check() 的原始 dict（fresh: True/False/None）。"""
    try:
        return _impl().check(snap or os.path.join(ROOT, "config/flow/templates.json"), root or ROOT)
    except Exception as e:                                     # noqa: BLE001
        return {"fresh": None, "reason": "新鲜度判据跑不起来：%s" % e}


def require_fresh(snap=None, root=None):
    """返回 (ok: bool, msg: str)。ok=False ⇒ 调用方必须 rc=22 且不读快照。"""
    r = check(snap, root)
    if r.get("fresh") is True:
        return True, ""
    if r.get("fresh") is None:
        return False, ("✗ snapshot_stale（不可判）：%s\n"
                       "  ⇒ 快照不可判 ≠ 快照新鲜；先修判据/重建，不许按空表继续"
                       % (r.get("reason") or "原因未知"))
    return False, ("✗ snapshot_stale：config/flow/templates.json 记录 doc_blob=%s，"
                   "而真源 %s 现算 sha256[:8]=%s（真源改了没重建）\n"
                   "  ⇒ 先跑 tools/flow-templates-build.py 重建快照；在此之前不许照读"
                   % (r.get("recorded"), r.get("source"), r.get("current_sha256")))
