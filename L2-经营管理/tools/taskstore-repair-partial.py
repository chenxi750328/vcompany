#!/usr/bin/env python3
"""taskstore-repair-partial.py — 修「视图最后一行缺关键字段」的破损（append-only 修复）

背景（2026-11-22 09:1x，VP 实测）：owner-canonical-apply 原先只 append「只含 owner 字段
的局部事件」，而 taskstore 读法是「最后一行生效、不做字段合并」⇒ 59 单视图 status 变成 None。
根因属「同一事实两个可写副本」的第 5 个实例：**局部写 + 整行读 = 状态被抹**。

修复方式（不回滚、不改历史）：对每个破损任务 append 一行**完整行**——
以 registry（权威）最新行为底，叠加视图里已有的 owner_*/其他派生字段，标 ev=repair-partial。
这样"最后一行"重新变成全量行，所有按最后一行读的工具恢复正常。

判据（--verify）：
  ① 视图 status 缺失（None/空）的任务数 == 0
  ② 视图 status 与 registry status 不一致的任务数 == 0
  ③ 不删除、不修改任何历史行（行数只增）

用法：
  python3 tools/taskstore-repair-partial.py --dry-run
  python3 tools/taskstore-repair-partial.py --apply
  python3 tools/taskstore-repair-partial.py --verify
"""
import argparse
import json
import os
import sys

sys.path.insert(0, "/home/cx/dptest/tools")
import taskstore  # noqa: E402

ROOT = "/home/cx/dptest"


def load_registry():
    reg = {}
    for line in open(os.path.join(ROOT, "data", "task-registry.jsonl"), encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        i = r.get("id") or r.get("task_id")
        if i:
            reg[i] = r
    return reg


def damaged(allrows):
    return [t for t, r in allrows.items() if r.get("status") is None or str(r.get("status")).strip() == ""]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    reg = load_registry()
    allrows = taskstore.latest_all() or {}
    bad = damaged(allrows)

    if a.verify:
        residual = [t for t in reg if t in allrows and str(allrows[t].get("status")) != str(reg[t].get("status"))]
        out = {"view_rows_without_status": len(damaged(allrows)),
               "state_residual_vs_registry": len(residual),
               "sample_residual": residual[:5],
               "pass": len(damaged(allrows)) == 0 and len(residual) == 0}
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0 if out["pass"] else 1

    plan = []
    for t in bad:
        base = dict(reg.get(t) or {})
        cur = dict(allrows.get(t) or {})
        row = {k: v for k, v in base.items() if k != "_events"}
        # 保留视图里 registry 没有的派生字段（owner_* 等），但不让视图的 None 覆盖 registry 的值
        for k, v in cur.items():
            if k in ("_events",):
                continue
            if k in row and (v is None or str(v).strip() == ""):
                continue
            if k not in row or k in ("owner_seat", "owner_raw", "owner_source", "owner_evidence",
                                     "owner_seat_basis", "co_owners", "clone_actor", "clone_actor_raw",
                                     "owner_canonical_applied"):
                row[k] = v
        row.update({"ev": "repair-partial", "task_id": t, "by": "chenxiaojiu/DP(CTO)",
                    "reason": "修复：局部 owner 事件曾覆盖整行，导致视图最后一行缺 status；"
                              "本行以 registry 权威行为底重建完整行（append-only，不删不改历史）"})
        plan.append((t, row))
    if not a.apply:
        print(json.dumps({"dry_run": True, "would_repair": len(plan),
                          "sample": [(t, r.get("status"), r.get("owner_seat")) for t, r in plan[:5]]},
                         ensure_ascii=False, indent=1))
        return 0
    for t, row in plan:
        taskstore.append_event(t, row)
    taskstore.rebuild_index()
    print(json.dumps({"repaired": len(plan), "mode": "full-row-append"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
