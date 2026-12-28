#!/usr/bin/env python3
"""task-field-gap.py — 建单字段缺口盘点（TSK-DEC-0402 裁 A 的回填输入）。

用途：只读盘点，不改台账。给 VP 拆批次用。
口径：取每张单的最后一行（最新状态），按字段统计缺失；「至少缺一项」按六字段判定。

六字段（裁 A）：
  created_ts / dispatcher / owner_seat / acceptance_criteria / dedup_key / stage|blocked_by
用法：
  python3 tools/task-field-gap.py                 # 汇总
  python3 tools/task-field-gap.py --list dispatcher --limit 20
  python3 tools/task-field-gap.py --active-only   # 只看活跃单
  python3 tools/task-field-gap.py --json
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys

REGISTRY = "/home/cx/dptest/data/task-registry.jsonl"
FIELDS = ["created_ts", "dispatcher", "owner_seat", "acceptance_criteria", "dedup_key"]

# 字段与状态分类只认唯一入口 tools/task-field-source.py（TSK-DEL-0580）。
# 本文件原先那段 `_im("task-status") if False` 是死代码，异常时静默返回 "unknown" ——
# 正是「8 / 14 / 29 三个答案」和「未知状态被当终态」的来源，已删除。
_here = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location(
    "task_field_source", os.path.join(_here, "task-field-source.py"))
fs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fs)


def _classify(status):
    """status -> active/waiting/terminal；未收录返回 None（不猜）。"""
    return fs.class_of(status)


def load() -> dict:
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


def _blank(r: dict, k: str) -> bool:
    """字段缺失判定：必须经 fs.has() 区分「没有这个键」与「值为 None」两种缺失。"""
    if not fs.has(r, k):
        return True
    return not str(fs.field(r, k) or "").strip()


def missing(r: dict) -> list[str]:
    out = []
    for k in FIELDS:
        if _blank(r, k):
            out.append(k)
    if _blank(r, "stage") and not (fs.has(r, "blocked_by") and r["blocked_by"]):
        out.append("stage|blocked_by")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", help="列出缺某字段的单")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--active-only", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict-unknown", action="store_true", help="有未收录状态时退出码 3")
    a = ap.parse_args()

    rows = load()
    items = list(rows.values())
    bad = fs.unknown_states(rows)
    excluded = []
    if a.active_only:
        # 活动 = 该卡**自己类别**的活动集里（AC②）；未覆盖类别不并入，只报数（AC⑤）。
        cov = fs.covered_categories()
        kept = []
        for r in items:
            # field() 在键缺失时抛 KeyError（AC① 不许拿 None 当存在）；判存在用 has()
            cat = fs.field(r, "category") if fs.has(r, "category") else None
            if cat in cov:
                if fs.has(r, "status") and fs.field(r, "status") in fs.active_states(cat):
                    kept.append(r)
            else:
                excluded.append(r)
        items = kept

    if a.list:
        key = a.list
        hit = [r for r in items if key in missing(r)]
        if a.json:
            print(json.dumps([{"id": r["id"], "status": r.get("status"), "created_ts": r.get("created_ts")}
                              for r in hit], ensure_ascii=False, indent=1))
            return 0
        print(f"缺 {key} 的单 {len(hit)} 张（范围 {'活跃' if a.active_only else '全量'}）")
        for r in hit[:a.limit]:
            print(f"  {r['id']:26s} {str(r.get('status')):12s} {str(r.get('created_ts') or '-')[:19]}")
        if len(hit) > a.limit:
            print(f"  … 其余 {len(hit) - a.limit} 张")
        return 0

    total = len(items)
    stats = {k: 0 for k in FIELDS + ["stage|blocked_by"]}
    any_missing = 0
    for r in items:
        m = missing(r)
        if m:
            any_missing += 1
        for k in m:
            stats[k] = stats.get(k, 0) + 1
    res = {"scope": "active" if a.active_only else "all", "total": total,
           "missing": stats, "at_least_one_missing": any_missing,
           "complete": total - any_missing}
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    print(f"范围：{res['scope']} ｜ 唯一单 {total}")
    for k, v in stats.items():
        print(f"  缺 {k:18s} {v:4d}  {v * 100.0 / max(total, 1):5.1f}%")
    print(f"\n至少缺一项 {any_missing} / {total}（{any_missing * 100.0 / max(total, 1):.1f}%）"
          f" ｜ 六字段齐 {res['complete']}")
    if a.active_only:
        cov = fs.covered_categories()
        glob_active = [r for r in excluded if fs.class_of(fs.field(r, "status")) == "active"]
        print(f"口径：活动 = 该卡自己类别（{'/'.join(cov)}）的活动集；未覆盖类别 {len(excluded)} 张已排除"
              f"（其中按全局 class 算 active 的 {len(glob_active)} 张**不计入**，不静默并入）。")
        print(f"自校：逐类 tally(active) 之和 = {sum(fs.tally(c, rows)['active'] for c in cov)}"
              f" ｜ 本命令 = {total}")
    print("注意：本工具只统计，不改台账；回填走 tools/task-update.py 并留 reason。")
    if bad:
        print("⚠ 未收录状态（未计入 active/terminal，须补 config/task-status-classes.json 或走 GOV-CHANGE）：")
        for st, ids in sorted(bad.items(), key=lambda kv: -len(kv[1])):
            print("    %-24s %4d 张  例=%s" % (st, len(ids), ids[:3]))
        if a.strict_unknown:
            return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
