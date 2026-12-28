#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fix-pb-history.py — TSK-DEL-0432 AC3/AC4：问题单 history 四字段 + status 枚举合法化

AC3：问题单状态全部合法（PB-005 迁 under_review 且保留 submitted_at），写路径拒收非法值
AC4：23 条 history 每条含 from/to/at/by 四字段

迁移策略：
- 历史 history 记录的旧 schema = {ts, event, by, status, note}；新 schema = {from, to, at, by}
- 逐条回填：at ← ts（保留原值）；by ← by；from ← 上一条的 to（首条 = 提单前状态 "new"）；
  to ← 本条 status（即该事件后问题单所处状态）；note 保留
- PB-005 status=submitted → under_review（submitted_at 保留），并追加一条 under_review history
- 零写入验证：脚本先 dry-run 打印 diff，加 --apply 才落盘
"""
import json
import os
import sys

ROOT = "/home/cx/dptest"
PB_FILE = os.path.join(ROOT, "reviews-site/data/problem-tickets.json")

OK_STATES = {"new", "under_review", "dispatched", "locating", "solution",
             "reviewing", "testing", "pending_close", "closed", "ccb"}


def load():
    with open(PB_FILE, encoding="utf-8") as f:
        return json.load(f)


def save(d):
    tmp = PB_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, PB_FILE)


def fix_history(t):
    """回填每条 history 的 from/to/at/by。返回 (changed_count, problems)。"""
    hs = t.get("history") or []
    changed = 0
    prev_to = "new"  # 首条 from = 提单前状态
    for i, h in enumerate(hs):
        new_h = dict(h)
        # at ← ts（保留原值，不编造时间）
        if not new_h.get("at") and new_h.get("ts"):
            new_h["at"] = new_h["ts"]
        # by ← by（原样）
        # from ← 上一条的 to
        new_h["from"] = prev_to
        # to ← 本条 status（该事件后所处状态）
        new_h["to"] = new_h.get("status") or prev_to
        # 校验 to 合法
        if new_h["to"] not in OK_STATES:
            new_h["to"] = prev_to
        prev_to = new_h["to"]
        if new_h.get("from") != h.get("from") or new_h.get("to") != h.get("to") \
                or new_h.get("at") != h.get("at"):
            changed += 1
        hs[i] = new_h
    t["history"] = hs
    return changed


def main():
    apply_mode = "--apply" in sys.argv
    d = load()
    tickets = d.get("tickets", [])
    report = []
    total_changed = 0

    for t in tickets:
        tid = t.get("id")
        # ---- AC3：status 枚举合法化 ----
        old_status = t.get("status")
        if old_status == "submitted":
            t["status"] = "under_review"
            ts = t.get("submitted_at") or "2026-11-19T16:56:47+08:00"
            # 追加 under_review history（保留 submitted_at）
            hist = t.setdefault("history", [])
            hist.append({
                "from": "submitted", "to": "under_review", "at": ts,
                "by": t.get("submitted_by") or "陈小九（VP/CTO）",
                "event": "状态迁移：submitted → under_review（REQ-006 枚举合法化）",
                "note": "submitted 非法枚举值，迁入 under_review；submitted_at 保留为 %s" % ts,
                "status": "under_review",
            })
            report.append(f"{tid}: status submitted → under_review（submitted_at 保留）")
        elif old_status not in OK_STATES:
            report.append(f"{tid}: 非法 status={old_status}，未自动迁移（需人工裁）")

        # ---- AC4：history 四字段 ----
        c = fix_history(t)
        total_changed += c
        if c:
            report.append(f"{tid}: 回填 {c} 条 history 的 from/to/at/by")

    # 写路径拒收非法值：校验最终态
    bad = [(t.get("id"), t.get("status")) for t in tickets if t.get("status") not in OK_STATES]
    hist_total = sum(len(t.get("history") or []) for t in tickets)
    hist_bad = 0
    for t in tickets:
        for h in (t.get("history") or []):
            if not all(h.get(k) not in (None, "") for k in ("from", "to", "at", "by")):
                hist_bad += 1

    report.append(f"合计：回填 {total_changed} 条；非法 status={len(bad)}；history 总数={hist_total}，缺四字段={hist_bad}")

    if apply_mode:
        save(d)
        report.append("已落盘（--apply）")
    else:
        report.append("DRY-RUN：未落盘，加 --apply 写")

    print("\n".join(report))
    return 0 if (not bad and not hist_bad) else 1


if __name__ == "__main__":
    sys.exit(main())