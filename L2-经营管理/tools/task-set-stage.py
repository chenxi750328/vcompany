#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-set-stage.py —— 改台账 stage 的唯一合法入口（追加式，带理由与历史）

由来（陈方瑟 2026-11-27 15:12 核出）：TSK-DEL-0608 的 stage 仍是「测试」。task-update.py 没有 --stage，
task-register.py 只建不改 ⇒ 改错阶段只能手写台账行。手写就是裸写，没有校验、没有理由、没有历史。

本工具守三条：
  1. stage 取值必须命中 VALID_STAGE（与 task-register.py 同一份词表，不各写一套）；
  2. 必须给 --reason（谁按什么口径改的），写进 change_history；
  3. 只追加新行（旧行保留，历史可追），并 flock 串行（对齐 mem-write.py 口径）。

用法：
  python3 tools/task-set-stage.py --id TSK-DEL-0608 --stage 闭环 --reason "QA 席的活在闭环段，测试阶段是误设" --by chenxiaojiu/DP
  python3 tools/task-set-stage.py --id TSK-DEL-0608 --show
退出码：0 成功／1 参数或校验失败／2 台账读写失败
"""
import argparse
import datetime
import fcntl
import json
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from write_commit import commit_ledger  # TSK-DEC-0684：统一提交原语

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data", "task-registry.jsonl")
try:
    from _stage_vocab import VALID_STAGE, STAGE_MEANS  # noqa: F401
except ImportError:
    from tools._stage_vocab import VALID_STAGE, STAGE_MEANS  # noqa: F401

sys.path.insert(0, os.path.join(ROOT, "tools"))
try:
    from ledger_row import sanitize_row  # noqa: E402
except Exception:  # 兜底：老环境无该模块
    def sanitize_row(row):
        return dict(row)


def load_rows():
    rows = []
    with open(REG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("{"):
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return rows


def latest(rows, tid):
    cur = None
    for r in rows:
        if r.get("id") == tid:
            cur = r
    return cur


def main():
    ap = argparse.ArgumentParser(description="改台账 stage（唯一合法入口，追加式）")
    ap.add_argument("--id", required=True)
    ap.add_argument("--stage")
    ap.add_argument("--reason", default="")
    ap.add_argument("--by", default="")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()

    rows = load_rows()
    cur = latest(rows, a.id)
    if not cur:
        print(f"✗ 台账无此单：{a.id}")
        return 1
    if a.show or not a.stage:
        print(f"{a.id}  stage={cur.get('stage')}  status={cur.get('status')}  owner={cur.get('owner_seat')}")
        print("  有效 stage：" + " / ".join(VALID_STAGE))
        return 0
    if a.stage not in VALID_STAGE:
        print(f"✗ 无效 stage：{a.stage}（有效：{' / '.join(VALID_STAGE)}）")
        return 1
    if not a.reason.strip():
        print("✗ 必须给 --reason（写进 change_history，否则下次没人知道为什么改）")
        return 1
    if a.stage == cur.get("stage"):
        print(f"= stage 已是「{a.stage}」，无需改动")
        return 0

    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    row = sanitize_row(dict(cur))
    row["stage"] = a.stage
    row["updated_ts"] = now
    row["change_history"] = list(row.get("change_history") or []) + [{
        "ts": now, "field": "stage", "from": cur.get("stage"), "to": a.stage,
        "by": a.by or "unknown", "reason": a.reason.strip(),
    }]
    with open(REG, "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
    commit_ledger(REG, task=row.get("id"))  # 落盘即提交；卡片上下文=本行 id
    print(f"✓ {a.id}  stage {cur.get('stage')} → {a.stage}（by={row['change_history'][-1]['by']}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
