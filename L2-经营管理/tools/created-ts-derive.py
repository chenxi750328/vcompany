#!/usr/bin/env python3
"""created-ts-derive.py — 建单时间（created_ts）的规范派生（TSK-DEC-0402 存量回填用）。

问题（VP 2026-11-21 实测 71/246 污染）：
  从「最新行的 change_history[0].ts」派生 ⇒ 取到的是最近一次改状态的时间（今天批量写入）
  ⇒ 老单的建单时间变成今天，SLA/静默统计全失真。

规范规则（本工具即口径，谁派生都用它）：
  ① 任一历史行有 created_ts            → 取最早那个值          置信度 high   口径 exact
  ② 否则取「首行 ts」（首行=建单那一行） → 派生                 置信度 medium 口径 first_row_ts
  ③ 否则取「最早的 updated_ts」         → 派生                 置信度 low    口径 earliest_updated_ts
  ④ 三者都没有                          → 不猜，标 unknown      置信度 none   口径 none

硬约束：
  - **永不使用最新行的 change_history**（那是变更记录，不是建单记录）
  - 落库必须带 created_ts_source（口径）+ created_ts_derived（是否派生），可复算
  - 派生值落在「本批写入窗口」（默认最近 24h）的，单独列出人工复核，不静默写库

用法：
  python3 tools/created-ts-derive.py                        # 汇总
  python3 tools/created-ts-derive.py --out /tmp/ct.json      # 导出明细（供回填工具消费）
  python3 tools/created-ts-derive.py --active-only           # 只看活跃单
  python3 tools/created-ts-derive.py --window-hours 24       # 污染窗口大小
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

REGISTRY = "/home/cx/dptest/data/task-registry.jsonl"
ACTIVE = {"open", "pending", "pending_dispatch", "in_progress", "proposed", "blocked"}
# 同一个 updated_ts 被这么多个 id 共用 ⇒ 判为批量导入写库时间，只给上界不给建单时刻
IMPORT_CLUSTER_MIN = 5


def load() -> dict:
    rows = collections.OrderedDict()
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
                rows.setdefault(r["id"], []).append(r)
    return rows


def parse_ts(s):
    if not s:
        return None
    try:
        d = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None
    # 台账里混着带/不带时区的值，统一成 aware（无时区的按本地 +08:00 认）
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone(dt.timedelta(hours=8)))
    return d


def derive(seq: list, cluster: dict | None = None) -> dict:
    """按 ①→⑥ 顺序派生；返回 created_ts / created_ts_bound / source / confidence。

    ① 任一历史行有 created_ts  → 最早值                 exact            high
    ② 否则有 created 字段      → 最早值                 created_field    high
    ③ 否则有 created_at 字段   → 最早值                 created_at_field high
    ④ 否则首行 ts                                      first_row_ts     medium
    ⑤ 否则最早 updated_ts，且该值**不是批量导入簇**      earliest_updated_ts medium
    ⑥ 否则最早 updated_ts，但该值被 ≥IMPORT_CLUSTER_MIN 个 id 共用
       ⇒ 这是导入写库时间，**不写 created_ts**，只写 created_ts_bound（上界）  bounded_import  low
    三者都没有 → none / unknown

    注意：created_ts_bound 的语义是「不晚于这一刻已存在」，不是建单时刻。
    """
    def first_of(key):
        vals = [r[key] for r in seq if r.get(key)]
        if not vals:
            return None
        return min(vals, key=lambda x: parse_ts(x) or dt.datetime.max.replace(tzinfo=dt.timezone.utc))

    v = first_of("created_ts")
    if v:
        return {"created_ts": v, "created_ts_bound": None, "created_ts_source": "exact",
                "created_ts_derived": False, "created_ts_confidence": "high"}
    for key, src in (("created", "created_field"), ("created_at", "created_at_field")):
        v = first_of(key)
        if v:
            return {"created_ts": v, "created_ts_bound": None, "created_ts_source": src,
                    "created_ts_derived": False, "created_ts_confidence": "high"}
    ts_list = [r["ts"] for r in seq if r.get("ts")]
    if ts_list:
        return {"created_ts": ts_list[0], "created_ts_bound": None, "created_ts_source": "first_row_ts",
                "created_ts_derived": True, "created_ts_confidence": "medium"}
    # ⑥.5 有 completed_ts 且早于最早 updated_ts ⇒ 用完工作为上界，避免被最近一次改状态（如今天）带偏
    _comp = first_of("completed_ts")
    _upd = first_of("updated_ts")
    if _comp:
        pc, pu = parse_ts(_comp), parse_ts(_upd)
        if (pu is None) or (pc and pc < pu):
            return {"created_ts": None, "created_ts_bound": _comp, "created_ts_source": "bounded_completed",
                    "created_ts_derived": True, "created_ts_confidence": "low"}
    v = _upd
    if v:
        n = (cluster or {}).get(str(v), 1)
        if n >= IMPORT_CLUSTER_MIN:
            return {"created_ts": None, "created_ts_bound": v, "created_ts_source": "bounded_import",
                    "created_ts_derived": True, "created_ts_confidence": "low",
                    "import_batch": str(v), "import_cluster_size": n}
        return {"created_ts": v, "created_ts_bound": v, "created_ts_source": "earliest_updated_ts",
                "created_ts_derived": True, "created_ts_confidence": "low"}
    # ⑦ 只有 completed_ts（完工时间）⇒ 只能给上界：不晚于完工时刻已存在
    v = first_of("completed_ts")
    if v:
        return {"created_ts": None, "created_ts_bound": v, "created_ts_source": "bounded_completed",
                "created_ts_derived": True, "created_ts_confidence": "low"}
    return {"created_ts": None, "created_ts_bound": None, "created_ts_source": "none",
            "created_ts_derived": False, "created_ts_confidence": "none"}


def main() -> int:
    ap = _UP()
    ap.add_argument("--out", help="明细导出路径")
    ap.add_argument("--active-only", action="store_true")
    ap.add_argument("--window-hours", type=float, default=24.0)
    a = ap.parse_args()

    rows = load()
    window_start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=a.window_hours)
    # 第一遍：找出「最早 updated_ts」的重复值分布（批量导入簇识别）
    cluster = collections.Counter()
    for tid, seq in rows.items():
        if seq[-1].get("created_ts"):
            continue
        if a.active_only and seq[-1].get("status") not in ACTIVE:
            continue
        prov = derive(seq)
        if prov["created_ts_source"] == "earliest_updated_ts" and prov["created_ts"]:
            cluster[str(prov["created_ts"])] += 1

    out, stats, dirty = [], collections.Counter(), []
    for tid, seq in rows.items():
        if seq[-1].get("created_ts"):
            continue  # 已有，不用派生
        if a.active_only and seq[-1].get("status") not in ACTIVE:
            continue
        d = derive(seq, cluster)
        stats[d["created_ts_source"]] += 1
        rec = {"id": tid, "status": seq[-1].get("status"), "rows": len(seq), **d,
               "derivation_basis": {"exact": "①历史行 created_ts", "created_field": "②created 字段",
                                    "created_at_field": "③created_at 字段", "first_row_ts": "④首行 ts",
                                    "earliest_updated_ts": "⑤最早 updated_ts（唯一值）",
                                    "bounded_import": "⑥批量导入簇（只给上界）",
                                    "bounded_completed": "⑦完成时间（只给上界）",
                                    "none": "⑦无"}[d["created_ts_source"]]}
        p = parse_ts(d["created_ts"])
        if p and p >= window_start:
            rec["suspicious"] = "派生值落在本批写入窗口内，需人工复核（不得静默写库）"
            dirty.append(tid)
        out.append(rec)

    res = {"scope": "active" if a.active_only else "all", "candidates": len(out),
           "by_source": dict(stats), "suspicious_in_window": len(dirty),
           "suspicious_ids": dirty[:20], "rule": "①created_ts ②created ③created_at ④首行ts ⑤唯一updated_ts ⑥导入簇→bound ⑦完成时间→bound（禁用 change_history）"}
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump({"meta": res, "items": out}, f, ensure_ascii=False, indent=1)
        print(f"导出 {a.out}（{len(out)} 条）")
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
