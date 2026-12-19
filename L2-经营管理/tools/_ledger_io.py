#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""台账读写口径（唯一实现）：坏行必须**可见**、行为必须**一致**。

由来（陈方瑟 2026-11-27 15:50 实测）：在台账副本里注入一条半行（printf 无尾换行），四个工具四种反应——
  task-update   → JSONDecodeError 崩（rc=1），一条半行让所有 status/note/AC 写入全废
  task-amend    → 正常 rc=0，继续追加（半行永久夹在中间）
  task-intent   → except: pass 静默跳过（少一条行，你看不见）
  check-receipt → 正常 rc=0
她给的判据（本模块照此实现）：
  1) 所有读侧遇坏行：stderr 打一行「第 N 行非法 JSON，已跳过」，并给计数 —— 不静默
  2) --strict 时：有坏行 rc≠0（给巡检脚本用）
  3) 不做校验和（改行格式要回填全量，收益不抵）；先统一读侧行为 + 让坏行可见
  4) 另起 tools/task-ledger-check.py 扫全量报坏行号，纳入日常巡检
"""
import json
import os
import sys

_warned = set()


def read_rows(path, strict=False, who=""):
    """读台账，返回 (rows, bad)。

    bad = [{"line": N, "err": "…", "head": "前 60 字"}]；坏行跳过但**必告警**（去重，同文件同次进程只报一遍）。
    strict=True ⇒ 有不坏行也不抛，交由调用方判 rc（本模块只负责如实报告）。
    """
    if not os.path.exists(path):
        return [], []
    rows, bad = [], []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            s = line.strip()
            if not s:
                continue
            try:
                rows.append(json.loads(s))
            except json.JSONDecodeError as e:
                bad.append({"line": i, "err": str(e)[:80], "head": s[:60]})
    if bad and (path, who) not in _warned:
        _warned.add((path, who))
        for b in bad:
            print(f"⚠ 台账第 {b['line']} 行非法 JSON，已跳过：{b['err']}｜{b['head']}", file=sys.stderr)
        print(f"⚠ 共 {len(bad)} 行非法 JSON（{os.path.basename(path)}）—— 跑 Tools 的写操作前请先修台账",
              file=sys.stderr)
    return rows, bad


# 核心键：一张卡的"身份"。任何一行缺这些键，说明这一行是**部分行（增量）**，不是全量快照。
CORE_KEYS = ("title", "acceptance_criteria", "test_cases", "status", "owner_seat",
             "agreements", "change_history")


def fold_rows(rows):
    """按 id 顺序 dict.update 折叠 —— 返回 (folded, info)。

    ★ 为什么不用"末行胜"（陈方瑟 2026-11-28 12:23 实测）：
      台账里存在**部分行**（backfill / correction / assign 这类脚本只写改动的键）。
      写全量快照的读者按"末行即真值"读时，缺的键被读成空值 ⇒ **已双签的卡被读成"从未签"**。
      她给的四个实例（0343/0345/DSH-EXAM3-155456/DSH-AUTH3-224719）末行都缺 agreements，
      合并读回来全是「双签有效」⇒ 末行胜口径**系统性低估了自己的合规度**。

    dict.update 的语义正好是我们要的：后行出现的键覆盖前行，后行**缺席**的键保留前值；
    因此显式写 null/[] 仍然能真的清空（不会被折叠"复活"）。
    info[tid] = {"rows": 行数, "partial": 部分行条数, "inherited": [被继承过的键]}
    """
    folded, info = {}, {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        tid = r.get("id") or r.get("task_id")
        if not tid:
            continue
        base = folded.setdefault(tid, {})
        st = info.setdefault(tid, {"rows": 0, "partial": 0, "inherited": []})
        st["rows"] += 1
        missing = [k for k in CORE_KEYS if k in base and k not in r]
        if missing:
            st["partial"] += 1
            for k in missing:
                if k not in st["inherited"]:
                    st["inherited"].append(k)
        base.update(r)
    return folded, info


def read_latest(path, task_id, strict=False, who="", fold=True):
    """按 id 取真值。fold=True（默认）⇒ 同 id 顺序折叠（部分行不再吃掉签名/AC）。

    fold=False 仅供需要"末行原文"的少数场景（例如报告某行本身写了什么）；此时不保证见到全量。
    """
    rows, bad = read_rows(path, strict=strict, who=who)
    if fold:
        folded, info = fold_rows(rows)
        cur = folded.get(task_id)
        st = info.get(task_id) or {}
        if cur is not None and st.get("partial"):
            print(f"⚠ {task_id} 有 {st['partial']} 条部分行（缺 {','.join(st['inherited'])}）"
                  f"—— 已按折叠读，末行原文不含这些键", file=sys.stderr)
        return cur, bad
    cur = None
    for r in rows:
        if (r.get("id") or r.get("task_id")) == task_id:
            cur = r
    return cur, bad
