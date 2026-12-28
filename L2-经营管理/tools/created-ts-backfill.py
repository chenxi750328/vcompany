#!/usr/bin/env python3
"""created_ts 考据补录（只读，不写 registry）—— tools/created-ts-backfill.py

为什么不能"猜"：
  data/task-registry.jsonl 里有 246 行没有 created_ts。创建时间是 **append-only 日志留不住的事实**
  （行本身没写就永远没有）。任何据此算出的"停留时长/SLA"都必须标明它是考据值、上界、还是不可考。

三档，绝不混用：
  A 考据（confidence=high）：change_history[0].ts —— 首次状态变更时间，真实创建早于它（上界）
  B 上界（confidence=low） ：只有 updated_ts —— 那是最后一次改，离创建更远，只能当 created_ts ≤ X
  C 不可考（confidence=none）：两者皆无

输出：reports/created-ts-backfill.jsonl（一行一条，带 evidence 字段，可回查）
不写 registry。重复跑幂等。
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
OUT = os.path.join(ROOT, "reports", "created-ts-backfill.jsonl")
REF_DATE = re.compile(r"(20\d{2}-\d{2}-\d{2})")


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


def earliest_change_ts(row):
    """change_history 里最早的 ts（含 from/to 记录）"""
    best = None
    ch = row.get("change_history")
    if isinstance(ch, list):
        for it in ch:
            if not isinstance(it, dict):
                continue
            ts = it.get("ts") or it.get("at") or it.get("time")
            d = parse(ts)
            if d and (best is None or d < best[0]):
                best = (d, ts, it.get("reason") or it.get("by") or "")
    return best


def parse(s):
    try:
        d = dt.datetime.fromisoformat(str(s))
    except Exception:
        return None
    return d.astimezone() if d.tzinfo is None else d


def main():
    ap = _UP()
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--sample", type=int, default=0, help="打印 N 条抽样供人工核对")
    a = ap.parse_args()

    latest, order = load_latest(REG)
    rows = []
    for tid in order:
        r = latest[tid]
        if r.get("created_ts"):
            continue
        ch = earliest_change_ts(r)
        upd = parse(r.get("updated_ts"))
        ref_dates = REF_DATE.findall(str(r.get("ref") or ""))
        rec = {
            "id": tid,
            "status": r.get("status"),
            "category": r.get("category"),
            "owner": r.get("owner_seat"),
            "title": (r.get("title") or "")[:100],
            "updated_ts": r.get("updated_ts"),
            "evidence": [],
        }
        if ch:
            rec["tier"] = "A"
            rec["confidence"] = "high"
            rec["created_ts_bound"] = ch[1]
            rec["kind_of_bound"] = "upper"       # 真实创建 ≤ 首次状态变更
            rec["evidence"].append({"field": "change_history[].ts", "value": ch[1], "hint": ch[2][:80]})
        elif upd:
            rec["tier"] = "B"
            rec["confidence"] = "low"
            rec["created_ts_bound"] = r.get("updated_ts")
            rec["kind_of_bound"] = "upper_last_touch"
            rec["evidence"].append({"field": "updated_ts", "value": r.get("updated_ts")})
        else:
            rec["tier"] = "C"
            rec["confidence"] = "none"
            rec["created_ts_bound"] = None
            rec["kind_of_bound"] = None
        if ref_dates:
            rec["ref_date_hints"] = sorted(set(ref_dates))[:3]
            rec["evidence"].append({"field": "ref", "value": rec["ref_date_hints"]})
        rec["note"] = ("考据值：首次状态变更时间，真实创建早于此；不得直接当 created_ts 写回 registry"
                       if rec["tier"] == "A" else
                       "上界：只有最后更新时间，不能当创建时间用" if rec["tier"] == "B" else
                       "无任何时间证据，停留时长不可算")
        rows.append(rec)

    # 同戳聚类 = 批量导入痕迹：同一时间戳被 ≥5 行共用 ⇒ 那是"导入时刻"，不是"创建时刻"
    ts_count = collections.Counter(str(r["created_ts_bound"]) for r in rows if r["tier"] == "A")
    for r in rows:
        if r["tier"] == "A":
            n = ts_count[str(r["created_ts_bound"])]
            r["same_ts_rows"] = n
            if n >= 5:
                r["import_suspected"] = True
                r["usable_for_sla"] = False
                r["note"] = ("该时间戳被 %d 行共用 ⇒ 批量导入时刻，不是真实创建时间；不可用于 SLA" % n)
            else:
                r["import_suspected"] = False
                r["usable_for_sla"] = True
        elif r["tier"] == "B":
            r["same_ts_rows"] = ts_count.get(str(r["created_ts_bound"]), 0)
            r["import_suspected"] = None
            r["usable_for_sla"] = False
        else:
            r["same_ts_rows"] = 0
            r["import_suspected"] = None
            r["usable_for_sla"] = False

    counts = collections.Counter(r["tier"] for r in rows)
    usable = sum(1 for r in rows if r.get("usable_for_sla"))
    bulk = sum(1 for r in rows if r.get("import_suspected"))
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    # 顺带落一份人看的 md
    md = os.path.join(ROOT, "reports", "created-ts-backfill.md")
    with open(md, "w", encoding="utf-8") as f:
        f.write("# created_ts 考据补录（只读，不写 registry）\n\n")
        f.write("生成：%s ｜ 缺 created_ts 共 %d 行\n\n" % (
            dt.datetime.now().astimezone().isoformat(timespec="seconds"), len(rows)))
        f.write("| 档 | 含义 | 条数 | 可否用于 SLA |\n|---|---|---|---|\n")
        f.write("| A | change_history 最早 ts（上界） | %d | 其中 %d 行同戳批量导入 ⇒ 实际可用 %d |\n" % (
            counts.get("A", 0), bulk, usable))
        f.write("| B | 只有 updated_ts（最后改动） | %d | 不可当创建时间 |\n" % counts.get("B", 0))
        f.write("| C | 无时间证据 | %d | 不可算，标 null |\n" % counts.get("C", 0))
        f.write("\n## 抽样核对（A 档前 10）\n\n| id | 上界 ts | 证据 |\n|---|---|---|\n")
        for r in [x for x in rows if x["tier"] == "A" and not x["import_suspected"]][:10]:
            f.write("| %s | %s | %s |\n" % (r["id"], r["created_ts_bound"],
                                            (r["evidence"][0].get("hint") or "")[:40]))
        f.write("\n## 抽样核对（B 档前 10）\n\n| id | updated_ts | 状态 | 标题 |\n|---|---|---|---|\n")
        for r in [x for x in rows if x["tier"] == "B"][:10]:
            f.write("| %s | %s | %s | %s |\n" % (r["id"], r["created_ts_bound"], r["status"], r["title"][:50]))
    print(json.dumps({"missing_created_ts": len(rows), "tiers": dict(counts),
                      "usable_for_sla": usable, "bulk_import_traces": bulk,
                      "out": a.out, "md": md}, ensure_ascii=False, indent=1))
    if a.sample:
        for r in rows[: a.sample]:
            # ★ 2026-11-29T14:0x：切片后输出**不是 JSON**（parser 直接失败），
            #   而这是 `--sample` 的机读形态 ⇒ 完整输出（样本行本就短；真长时读者要的正是全字段）。
            print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
