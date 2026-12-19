#!/usr/bin/env python3
"""revert-reason-repair.py — 修复「同态重写只打标记、没写 revert_reason」的存量行。

背景（2026-11-21）：
  task-update.py 的 blocked→blocked 同态重写首版只写了 same_state_rewrite=true 标记，
  revert_reason 没落盘（VP 实测：动作 114 / 生效 0）。
  代码已修（新增 new_row["revert_reason"] = args.reason），本工具负责把已跑过的存量行补上：
  取该行 change_history 里最后一条同态重写的 reason，重放一次 task-update 同态重写。

用法：
  python3 tools/revert-reason-repair.py --dry-run   # 只看要改哪些、改成什么
  python3 tools/revert-reason-repair.py             # 真改（逐条走 task-update，留痕 change_history）
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys

REGISTRY = "/home/cx/dptest/data/task-registry.jsonl"
PREFIXES = ("NODISPATCH:", "WAITSEAT:", "WAITEXTERNAL:")


def latest_rows() -> dict:
    out = {}
    with open(REGISTRY, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("id"):
                out[r["id"]] = r
    return out


def pending_fix(rows: dict) -> list[tuple[str, str]]:
    todo = []
    for tid, r in rows.items():
        if not r.get("same_state_rewrite"):
            continue
        rr = str(r.get("revert_reason") or "")
        if rr.upper().startswith(PREFIXES):
            continue
        reason = ""
        for h in reversed(r.get("change_history") or []):
            if isinstance(h, dict) and str(h.get("reason") or "").upper().startswith(PREFIXES):
                reason = str(h["reason"]).strip()
                break
        if reason:
            todo.append((tid, reason))
    return todo


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    rows = latest_rows()
    todo = pending_fix(rows)
    print(f"待修复 {len(todo)} 行（同态重写已标记但 revert_reason 未带前缀）")
    if a.dry_run:
        for tid, reason in todo[:8]:
            print(f"  {tid} ← {reason[:70]}")
        if len(todo) > 8:
            print(f"  … 其余 {len(todo) - 8} 条同类")
        return 0

    ok = fail = 0
    for tid, reason in todo:
        p = subprocess.run(
            [sys.executable, "/home/cx/dptest/tools/task-update.py",
             "--id", tid, "--status", "blocked", "--reason", reason],
            capture_output=True, text=True,
        )
        try:
            res = json.loads(p.stdout.strip().splitlines()[-1])
            good = bool(res.get("success"))
        except Exception:
            good = False
        if good:
            ok += 1
        else:
            fail += 1
            print(f"  FAIL {tid}: {(p.stdout or p.stderr)[-160:]}")
    print(f"修复完成：成功 {ok} / 失败 {fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
