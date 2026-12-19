#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-tc-audit.py — 三阶自证：`task-update --test-cases` 必须留 change_history 痕迹。

为什么（陈方瑟 2026-11-28 追查 TSK-DEL-0586）：
  补用例会改变 intent_hash（两签同时作废），但本通道以前**只写 test_cases 不写 change_history**
  ⇒ 内容变了零痕迹。0586 实测：11:53:27 双签（4 条，046bdb6d）→ 12:24:19~12:24:20 四行把用例
  补到 8 条（32d9ba1d→efd46e61→c0f8fd67→c3430723），change_history 至今只有那条 status_change。
  「谁改的、何时改的、改了什么」全都查不到 —— 「双签失效无人知」的根因有一半在这里。

三阶：
  一阶 好实现：补一条用例 ⇒ change_history 多一条 action=intent_changed，before_n/after_n 对得上
  二阶 坏实现：同一张卡**不改内容**（用例重复送同一条）⇒ 不许多写痕迹（避免"每次都留痕"式噪声）
  三阶 变异体：把追加痕迹那段关掉 ⇒ 一阶断言必须失败（证明本判据不是恒绿）

用法：python3 tools/_test-tc-audit.py  ⇒ 末尾「合计 三阶全过」，rc=0
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL = os.path.join(ROOT, "data", "task-registry.jsonl")
TASK = "TSK-DEL-0586"


def run_update(reg, extra, reason="三阶自证用"):
    env = dict(os.environ, TASK_REGISTRY=reg)
    cmd = [sys.executable, os.path.join(ROOT, "tools", "task-update.py"),
           "--id", TASK, "--test-cases", extra, "--reason", reason]
    return subprocess.run(cmd, capture_output=True, text=True, env=env)


def last_row(reg):
    row = None
    with open(reg, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("id") == TASK:
                row = d
    return row


def audit_entries(row):
    return [e for e in (row.get("change_history") or [])
            if isinstance(e, dict) and e.get("action") == "intent_changed"]


def main():
    if not os.path.exists(REAL):
        print("[skip] 真台账不存在:", REAL)
        return 2
    ok_all = True

    # ── 一阶：补一条新用例 ⇒ 必须留痕 ──────────────────────────────
    tmp1 = tempfile.mktemp(suffix=".jsonl")
    shutil.copy(REAL, tmp1)
    before = len(audit_entries(last_row(tmp1)))
    nb = len(last_row(tmp1).get("test_cases") or [])
    r = run_update(tmp1, "一阶探针：must_leave_trace ⇒ 必须 change_history 出现 intent_changed")
    after_row = last_row(tmp1)
    ent = audit_entries(after_row)
    na = len(after_row.get("test_cases") or [])
    t1 = (r.returncode == 0 and len(ent) == before + 1 and na == nb + 1
          and ent and ent[-1].get("before_n") == nb and ent[-1].get("after_n") == na)
    print(f"一阶 好实现留痕（intent_changed 形状）：rc={r.returncode} 痕迹 {before}→{len(ent)} 用例 {nb}→{na} ⇒ {'PASS' if t1 else 'FAIL'}")
    ok_all &= t1

    # ── 二阶：重复送同一条用例（内容不变）⇒ 不许多写痕迹 ────────────
    before2 = len(audit_entries(last_row(tmp1)))
    r2 = run_update(tmp1, "一阶探针：must_leave_trace ⇒ 必须 change_history 出现 intent_changed")
    after2 = len(audit_entries(last_row(tmp1)))
    t2 = (after2 == before2)
    print(f"二阶 内容未变不多写痕迹：痕迹 {before2}→{after2} ⇒ {'PASS' if t2 else 'FAIL'}")
    ok_all &= t2

    # ── 三阶：变异体（关掉留痕）⇒ 一阶必须失败 ────────────────────
    src = open(os.path.join(ROOT, "tools", "task-update.py"), encoding="utf-8").read()
    marker = 'if args.test_cases and len(new_row.get("test_cases") or []) != len(current.get("test_cases") or []):'
    if marker not in src:
        print("三阶 变异体：找不到留痕判断点（实现被改写？）⇒ BLOCKED")
        ok_all = False
    else:
        mut = src.replace(marker, "if False:", 1)
        mutdir = tempfile.mkdtemp(prefix="mut-tc-")
        # 变异体必须放在 tools/ 里才能 import 同级模块
        mutpath = os.path.join(ROOT, "tools", "_mut-task-update.py")
        open(mutpath, "w", encoding="utf-8").write(mut)
        try:
            tmp2 = tempfile.mktemp(suffix=".jsonl")
            shutil.copy(REAL, tmp2)
            b3 = len(audit_entries(last_row(tmp2)))
            env = dict(os.environ, TASK_REGISTRY=tmp2)
            subprocess.run([sys.executable, mutpath, "--id", TASK, "--test-cases",
                            "三阶探针：mutant_should_not_trace ⇒ 变异体下不该留痕", "--reason", "三阶"],
                           capture_output=True, text=True, env=env)
            a3 = len(audit_entries(last_row(tmp2)))
            t3 = (a3 == b3)
            print(f"三阶 变异体（关掉留痕）：痕迹 {b3}→{a3} ⇒ {'PASS（被判据抓住）' if t3 else 'FAIL（判据恒绿）'}")
            ok_all &= t3
        finally:
            if os.path.exists(mutpath):
                os.remove(mutpath)
            shutil.rmtree(mutdir, ignore_errors=True)

    for p in (tmp1,):
        if os.path.exists(p):
            os.remove(p)
    print("合计 三阶全过" if ok_all else "合计 有断言失败")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
