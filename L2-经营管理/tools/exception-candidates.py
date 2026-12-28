#!/usr/bin/env python3
"""静默任务 → 例外节点候选（只读，不建单、不派单）—— tools/exception-candidates.py

总裁 2026-11-21 的模型：例外状态"事先可能不知道"，所以图必须是动态的 ——
预先声明的是**规则**，例外节点在运行时插入。本工具就是那条规则：

  规则 ⑤ 兜底：任何节点静默超过自身 SLA 且无出边 ⇒ 机械生成例外节点候选

机械判据（不含任何语义猜测）：
  候选 = 状态仍活跃（open/pending/pending_dispatch/in_progress/stale）
        且 updated_ts 距今 ≥ --silent-hours
  排除 = 合法等待（等人/等澄清/已上台）
          owner_seat == president            → 合法等待：等总裁
          status == pending_clarification    → 合法等待：等澄清
          ref 以 stage: 开头                  → 合法等待：已进总裁待办台
          TSK-GRV-*                          → 值班任务，本就会自己刷新

  需要语义判断的地方**不猜**：标记 need_self_report=true，交给责任席自报"是否已事实完成"。

输出：reports/exception-candidates.jsonl（一行一条候选，带证据）+ reports/exception-candidates.md
"""
import collections
import datetime as dt
import json
import os
import re

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data", "task-registry.jsonl")
OUT = os.path.join(ROOT, "reports", "exception-candidates.jsonl")
MD = os.path.join(ROOT, "reports", "exception-candidates.md")

ACTIVE = ("open", "pending", "pending_dispatch", "in_progress", "stale")
LEGAL_OWNER = ("president",)


def parse(s):
    try:
        d = dt.datetime.fromisoformat(str(s))
    except Exception:
        return None
    return d.astimezone() if d.tzinfo is None else d


def load_latest(path):
    latest, order = {}, []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            tid = r.get("id")
            if not tid:
                continue
            if tid not in latest:
                order.append(tid)
            latest[tid] = r
    return latest, order


def main():
    ap = _UP()
    ap.add_argument("--silent-hours", type=float, default=48.0)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--top", type=int, default=15)
    a = ap.parse_args()

    latest, order = load_latest(REG)
    now = dt.datetime.now(dt.timezone.utc).astimezone()

    cands, legal, unknown_time = [], [], []
    for tid in order:
        r = latest[tid]
        st = r.get("status")
        if st not in ACTIVE:
            continue
        if re.match(r"^TSK-GRV-", tid):
            continue
        upd = parse(r.get("updated_ts"))
        if not upd:
            unknown_time.append(tid)
            continue
        hours = (now - upd).total_seconds() / 3600.0
        if hours < a.silent_hours:
            continue
        owner = r.get("owner_seat")
        ref = str(r.get("ref") or "")
        reason = None
        if owner in LEGAL_OWNER:
            reason = "legal_wait:president"
        elif st == "pending_clarification":
            reason = "legal_wait:clarification"
        elif ref.startswith("stage:"):
            reason = "legal_wait:staged"
        base = {
            "id": tid,
            "kind": "exception" if tid.startswith("TSK-DEC-") else "work",
            "status": st,
            "owner": owner,
            "silent_hours": round(hours, 1),
            "updated_ts": r.get("updated_ts"),
            "category": r.get("category"),
            "title": (r.get("title") or "")[:100],
        }
        if reason:
            legal.append({**base, "legal_reason": reason})
        else:
            # 语义判断不在这里做：需责任席自报"是否已事实完成"
            cands.append({
                **base,
                "proposed_node": {"kind": "exception", "state": "exception_open",
                                  "owner": "chenxiaoqi",  # CCB 席
                                  "trigger": "silent_over_sla"},
                "proposed_edge": {"from": tid, "type": "escalates_from"},
                "need_self_report": base["kind"] == "work",
                "evidence": {"field": "updated_ts", "value": r.get("updated_ts"),
                             "silent_hours": round(hours, 1),
                             "acceptance_criteria": (r.get("acceptance_criteria") or "")[:120]},
                "note": "机械规则命中：静默超 SLA。是否真的该走 CCB 评审，由责任席自报确认后再生效",
            })

    cands.sort(key=lambda x: -x["silent_hours"])
    legal.sort(key=lambda x: -x["silent_hours"])

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        for r in cands:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    by_owner = collections.Counter(r["owner"] for r in cands)
    by_cat = collections.Counter(r["category"] for r in cands)
    stats = {
        "silent_hours_threshold": a.silent_hours,
        "candidates": len(cands),
        "legal_waits": len(legal),
        "no_updated_ts": len(unknown_time),
        "need_self_report": sum(1 for r in cands if r["need_self_report"]),
        "by_owner": dict(by_owner.most_common(6)),
        "by_category": dict(by_cat.most_common(6)),
    }

    with open(MD, "w", encoding="utf-8") as f:
        f.write("# 例外节点候选（机械规则，只读）\n\n生成：%s\n\n" % now.isoformat(timespec="seconds"))
        f.write("规则：状态仍活跃 + 静默 ≥%dh + 非合法等待 ⇒ 生成例外节点候选\n\n" % int(a.silent_hours))
        f.write("| 项 | 数量 |\n|---|---|\n")
        f.write("| 候选（建议插例外节点） | %d |\n" % len(cands))
        f.write("| 合法等待（等人/等澄清/已上台） | %d |\n" % len(legal))
        f.write("| 缺 updated_ts（不可判） | %d |\n" % len(unknown_time))
        f.write("| 其中需责任席自报确认 | %d |\n\n" % stats["need_self_report"])
        f.write("## 按 owner\n\n| owner | 候选数 |\n|---|---|\n")
        for k, v in by_owner.most_common(8):
            f.write("| %s | %d |\n" % (k, v))
        f.write("\n## 静默最久 %d 条（供人工核对）\n\n| id | 类型 | 状态 | owner | 静默 h | 标题 |\n|---|---|---|---|---|---|\n" % a.top)
        for r in cands[: a.top]:
            f.write("| %s | %s | %s | %s | %s | %s |\n" % (
                r["id"], r["kind"], r["status"], r["owner"], r["silent_hours"], r["title"][:52]))
        f.write("\n## 合法等待（不生成候选）前 %d 条\n\n| id | 状态 | owner | 静默 h | 原因 | 标题 |\n|---|---|---|---|---|---|\n" % a.top)
        for r in legal[: a.top]:
            f.write("| %s | %s | %s | %s | %s | %s |\n" % (
                r["id"], r["status"], r["owner"], r["silent_hours"], r["legal_reason"], r["title"][:44]))

    print(json.dumps({**stats, "out": a.out, "md": MD}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
