#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""runs-backfill-reason.py — 给历史 cannot_start 行补 reason 痕迹（S0-3 判据）。

问题（STEP0 判据 S0-3）：cannot_start 必须说清「为什么起不来」。实测 51 条 cannot_start 里
47 条带 reason（session_busy 38 / duplicate_task 5 / seat_unresolved 2 / deliver_failed 2），
**4 条为空** —— 都产生于 2026-11-23，那时 run-layer 还没有 reject() 统一落 reason 的路径。

口径（两条，缺一条就是伪造）：
  1. **不改历史行**：台账 append-only，补记只能是新行（state 保持 cannot_start，加 backfill 字段）。
  2. **不编原因**：这 4 条现存证据只有 exit_code=3。exit_code=3 在 run-layer 的语义是
     「cannot_start」本身，**不足以区分** session_busy / duplicate_task / deliver_failed / seat_unresolved。
     所以 reason 一律写 `unrecorded_historical`，而不是挑一个好看的枚举塞进去。

用法：
  python3 tools/runs-backfill-reason.py            # 看：哪些行需要补
  python3 tools/runs-backfill-reason.py --apply    # 补（幂等：已补过的不重复）
退出码：0=无需补或补完 1=仍有缺（--apply 后不该出现）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = os.environ.get("RUNS_LEDGER") or os.path.join(ROOT, "data/dispatch/runs.jsonl")

MARK = "unrecorded_historical"


def load():
    rows = []
    with open(RUNS, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    return rows


def latest(rows):
    out = {}
    for r in rows:
        rid = r.get("run_id")
        if rid:
            out[rid] = r
    return out


def needed(cur):
    """需要补的行：cannot_start 且既无 reason 也无 backfill 痕迹。"""
    return {rid: r for rid, r in cur.items()
            if r.get("state") == "cannot_start"
            and not str(r.get("reason") or "").strip()
            and r.get("reason_backfill") != MARK}


def main():
    ap = argparse.ArgumentParser(description="历史 cannot_start 行补 reason 痕迹（不改历史行）")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    rows = load()
    cur = latest(rows)
    todo = needed(cur)
    total_bad = sum(1 for r in cur.values() if r.get("state") == "cannot_start"
                    and not str(r.get("reason") or "").strip())
    print(f"[backfill] cannot_start 总数 "
          f"{sum(1 for r in cur.values() if r.get('state') == 'cannot_start')}，"
          f"缺 reason {total_bad} 条，本次需补 {len(todo)} 条")

    if not todo:
        print("[backfill] 无事可做（历史缺口已补记）")
        return 0

    if not a.apply:
        for rid, r in todo.items():
            print(f"  待补 {rid} ag={r.get('ag')} task={r.get('task')} started={r.get('started_at')}")
        print("[backfill] 加 --apply 执行（append-only，不改历史行）")
        return 1

    now = datetime.now().astimezone().isoformat()
    with open(RUNS, "a", encoding="utf-8") as f:
        for rid, r in todo.items():
            new = dict(r)
            new.update({
                "reason": MARK,
                "reason_backfill": MARK,
                "reason_backfilled_at": now,
                "reason_backfill_note": (
                    "该行产生于 2026-11-23，run-layer 尚未统一落 reason（reject() 之前）。"
                    "现存证据只有 exit_code=3，不足以区分 session_busy / duplicate_task / "
                    "deliver_failed / seat_unresolved ⇒ 不编原因，按 unrecorded_historical 记账。"
                    "不改历史行，本条是新追加行。"),
                "superseded_status_row": True,
            })
            f.write(json.dumps(new, ensure_ascii=False) + "\n")
            print(f"  补记 {rid} → reason={MARK}")
    cur2 = latest(load())
    left = [rid for rid, r in cur2.items()
            if r.get("state") == "cannot_start" and not str(r.get("reason") or "").strip()]
    print(f"[backfill] 补记完成；仍缺 reason {len(left)} 条")
    return 0 if not left else 1


if __name__ == "__main__":
    sys.exit(main())
