#!/usr/bin/env python3
"""field-recover-from-history.py — 从台账历史行恢复被后续整行覆盖写丢的字段（append-only）

适用（2026-11-22 两次实测）：
  · owner_seat 被局部事件冲空 → 166 条误判 unfillable
  · title / acceptance_criteria 被无 by/ev 的老写入冲空 → 「缺字段」其实是「丢字段」
判据（VP 裁）：
  · **回填只能搬历史，不能造历史**。本工具只搬台账里真实出现过的值，带行号证据。
  · 「当前有值」不提：只处理当前为空、历史有值的。
  · 目标字段逐条可查：--field title --field acceptance_criteria

用法：
  python3 tools/field-recover-from-history.py --field title --field acceptance_criteria --dry-run
  python3 tools/field-recover-from-history.py --field title --field acceptance_criteria --apply
  python3 tools/field-recover-from-history.py --task TSK-DEL-20261106-WB-FIX --field title --apply
"""
import argparse
import json
import os
import sys

sys.path.insert(0, "/home/cx/dptest/tools")
import taskstore  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from write_commit import commit_ledger  # TSK-DEC-0684：统一提交原语

ROOT = "/home/cx/dptest"
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")
DEFAULT_FIELDS = ("title", "acceptance_criteria")
# 写回时**必须**带上这些字段的「历史最后非空值」——否则拿一行本来就残缺的行当底，
# 会在修复 title 的同时把 owner_seat/category/dedup_key 又冲空一次（2026-11-22 实际发生过）
FILL_FROM_HISTORY = ("status", "owner_seat", "category", "created_ts", "dedup_key",
                     "period", "title", "acceptance_criteria")


def load_history():
    hist = {}
    for lineno, line in enumerate(open(REGISTRY, encoding="utf-8"), 1):
        line = line.strip()
        if not line:
            continue
        d = json.loads(line)
        i = d.get("id") or d.get("task_id")
        if i:
            hist.setdefault(i, []).append((lineno, d))
    return hist


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--field", action="append", default=[], help="要恢复的字段（默认 title + acceptance_criteria）")
    ap.add_argument("--task", action="append", default=[], help="只处理这些 id（默认为全部）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    fields = a.field or list(DEFAULT_FIELDS)
    hist = load_history()
    view = taskstore.latest_all() or {}

    plan = []
    for tid, rows in hist.items():
        if a.task and tid not in a.task:
            continue
        # 「当前是否缺」以 registry 最后一行（权威）为准；视图有值不算数
        # （2026-11-22：先前先写视图导致 registry 与视图分叉，任务被判成两种状态）
        cur = rows[-1][1]
        lost = {}
        for f in fields:
            if str(cur.get(f) or "").strip():
                continue                      # 当前有值 → 不动
            ev = [(ln, d.get(f)) for ln, d in rows if str(d.get(f) or "").strip()]
            if not ev:
                continue                      # 历史从无 → 是真缺口，交 spec_gap，不造
            ln, val = ev[-1]                  # 最后一条非空历史值
            lost[f] = (val, ln)
        if lost:
            plan.append((tid, lost))

    dry = {
        "dry_run": not a.apply,
        "fields": fields,
        "tasks_with_recoverable_fields": len(plan),
        "by_field": {f: sum(1 for _, d in plan if f in d) for f in fields},
        "sample": [{"task": t, "recover": {f: {"line": ln, "value": str(v)[:60]} for f, (v, ln) in d.items()}}
                   for t, d in plan[:5]],
    }
    if not a.apply:
        print(json.dumps(dry, ensure_ascii=False, indent=1))
        return 0

    done = 0
    for tid, lost in plan:
        # 权威副本 = registry：恢复必须以 registry 最后一行（全量）为底，append 回 registry；
        # 再同步写一份到视图。2026-11-22 教训：先前只写视图 ⇒ registry 仍缺值，
        # 而 task-update 的守卫读 registry ⇒ 同一任务被判成两种状态（WB-FIX 被误标 spec_gap）。
        rows_h = hist.get(tid) or [(0, {})]
        reg_base = dict(rows_h[-1][1])
        for f in FILL_FROM_HISTORY:                       # 历史最后非空值补底，绝不冲空
            if str(reg_base.get(f) or "").strip():
                continue
            evs = [d.get(f) for _ln, d in rows_h if str(d.get(f) or "").strip()]
            if evs:
                reg_base[f] = evs[-1]
        reg_row = {k: v for k, v in reg_base.items() if k != "_events"}
        reg_row.update({f: v for f, (v, _ln) in lost.items()})
        reg_row.update({"ev": "field-recover", "by": "chenxiaojiu/DP(CTO)",
                        "reason": "从台账历史行恢复被整行覆盖写丢的字段（append-only，只搬历史不造值）",
                        "recovered_fields": {f: "registry L%d" % ln for f, (_v, ln) in lost.items()}})
        with open(REGISTRY, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(reg_row, ensure_ascii=False) + "\n")
        base = taskstore.effective(tid) or {}
        row = {k: v for k, v in base.items() if k != "_events"}
        row.update({f: v for f, (v, _ln) in lost.items()})
        row.update({
            "ev": "field-recover", "task_id": tid, "by": "chenxiaojiu/DP(CTO)",
            "reason": "从台账历史行恢复被整行覆盖写丢的字段（append-only，只搬历史不造值）",
            "recovered_fields": {f: "registry L%d" % ln for f, (_v, ln) in lost.items()},
        })
        taskstore.append_event(tid, row)
        done += 1
    # task=None 是**有理由的**：本处一次写多张卡（批处理），没有单一卡片上下文。
    # 按 VP 2026-11-29T19:23 裁：无 task 上下文 ⇒ 静默不做（不告警、不产生待提交记录）。
    # ⇒ 这里刻意不传 task：传任意一张都会给那张卡记上不属于它的提交。
    commit_ledger(REGISTRY)  # TSK-DEC-0684 AC⑥：落盘即提交（失败只落清单，不拒写）
    taskstore.rebuild_index()
    print(json.dumps({"recovered_tasks": done, "fields": fields}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
