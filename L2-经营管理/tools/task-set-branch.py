#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-set-branch.py — 把「这张单在哪个分支」写回台账（append-only）

背景（总裁 2026-11-23 10:3x 批）：每个 TASK 的项目/FT 定义 Git 分支策略，
但台账里没有 branch 字段 ⇒ "这单在哪个分支、合到哪"查不到。
规范：docs/04-ops/Git分支策略_V1_20261123.md §5

纪律：只追加（同 id 后写覆盖前写）；不改别的字段；branch_history 留全部历史。
用法：
  python3 tools/task-set-branch.py --task TSK-DEL-0441 --branch task/TSK-DEL-0441-schedule-registry
  python3 tools/task-set-branch.py --task TSK-DEL-0441 --show
退出码：0 成功 / 2 台账无此单 / 20 拒绝（分支名不合规或未给理由）
"""
from __future__ import annotations
import argparse, datetime, json, os, re, sys
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from write_commit import commit_ledger  # TSK-DEC-0684：统一提交原语

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
ALLOWED = re.compile(r"^(main|release/[^/]+|feat/[^/]+|task/[^/]+|fix/[^/]+|chore/[^/]+)$")


def latest(tid):
    row = None
    if not os.path.exists(REG):
        return None
    with open(REG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("id") == tid:
                row = d
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--branch", default="")
    ap.add_argument("--reason", default="")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()

    cur = latest(a.task)
    if not cur:
        print(json.dumps({"ok": False, "problems": [f"台账无此单: {a.task}"]}, ensure_ascii=False))
        return 2
    if a.show:
        print(json.dumps({"ok": True, "task": a.task, "branch": cur.get("branch"),
                          "history": cur.get("branch_history") or []}, ensure_ascii=False))
        return 0
    br = a.branch.strip()
    if not br:
        print(json.dumps({"ok": False, "problems": ["必须给 --branch"]}, ensure_ascii=False))
        return 20
    if not ALLOWED.match(br):
        print(json.dumps({"ok": False, "problems": [f"分支名不合规: {br}（允许 main|release/*|feat/*|task/*|fix/*|chore/*）"]},
                         ensure_ascii=False))
        return 20
    tid_in_branch = re.search(r"TSK-[A-Z]+-\d+", br)
    # 2026-11-23 14:48：功能分支 feat/<FT>-v<版本> 不含单号是**正常的**（R-20261187 一分支一工作树，
    # FT 下多张单共用）⇒ 允许登记，但必须有 --reason 说明该单在哪条 FT 分支上
    if not tid_in_branch and not (br.startswith(("feat/", "release/")) and a.reason):
        if br.startswith(("feat/", "release/")):
            print(json.dumps({"ok": False, "problems": [f"{br} 不含单号，需 --reason '该单在 FT/发布分支上工作' 才能登记"]}, ensure_ascii=False))
        else:
            print(json.dumps({"ok": False, "problems": [f"分支名须含任务号（一 TASK 一分支）: {br}"]}, ensure_ascii=False))
        return 20
    if tid_in_branch and tid_in_branch.group(0) != a.task and not a.reason:
        print(json.dumps({"ok": False, "problems": [f"分支含 {tid_in_branch.group(0)} 与单号 {a.task} 不符；如确属同一单请给 --reason"]},
                         ensure_ascii=False))
        return 20
    if cur.get("branch") == br:
        print(json.dumps({"ok": True, "task": a.task, "branch": br, "note": "未变更"}, ensure_ascii=False))
        return 0

    row = dict(cur)
    hist = list(row.get("branch_history") or [])
    hist.append({"from": cur.get("branch"), "to": br, "at": datetime.datetime.now().isoformat(timespec="seconds"),
                 "reason": a.reason or "首次登记/切换分支"})
    row["branch"] = br
    row["branch_history"] = hist
    for k in ("status", "owner_seat", "agreements", "acceptance_criteria", "test_cases"):
        if row.get(k) != cur.get(k):
            print(json.dumps({"ok": False, "problems": [f"E_FIELD_TOUCHED: {k}"]}, ensure_ascii=False))
            return 20
    with open(REG, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    commit_ledger(REG, task=row.get("id"))  # 落盘即提交；卡片上下文=本行 id（显式参数）
    print(json.dumps({"ok": True, "task": a.task, "branch": br, "history": len(hist)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
