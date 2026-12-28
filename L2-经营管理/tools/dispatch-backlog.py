#!/usr/bin/env python3
"""dispatch-backlog.py — 「这么多单为什么不推进」的可复算账（不是解释，是账）。

回答总裁 2026-11-21 的质问：TASK 一堆有问题、不推进、也不派单。
做法：把未终结单按「卡在哪一步」分桶，每桶给 owner / 派单留痕 / 年龄，再给按 owner 的派单清单。

三个必看的数（数据源 data/task-registry.jsonl，唯一真源）：
  1) 未终结数 & 状态分布
  2) **无 dispatcher 的比例** —— 派单这件事有没有留痕
  3) 今日关单数 —— 推进的最终判据（不是 updated_ts，那是批量改写也会涨）

用法：
  python3 tools/dispatch-backlog.py            # 人读摘要
  python3 tools/dispatch-backlog.py --json     # 机读
  python3 tools/dispatch-backlog.py --md       # 出报告（reports/dispatch-backlog-YYYYMMDD.md）
  python3 tools/dispatch-backlog.py --plan     # 按 owner 的派单清单（可交给派单执行）
"""
from __future__ import annotations

import collections
import datetime
import json
import os
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "/home/cx/dptest"
REG = f"{BASE}/data/task-registry.jsonl"
TERMINAL = {"closed", "canceled", "cancelled", "done", "verified", "accepted", "rejected"}
# 卡点分类：每一类都要能回答「谁该动手」和「为什么现在没动」
BUCKETS = [
    ("blocked_nodispatch", "阻塞·从未派单", lambda r: str(r.get("status")) == "blocked"
     and str(r.get("revert_reason") or "").startswith("NODISPATCH")),
    ("blocked_other", "阻塞·其它原因", lambda r: str(r.get("status")) == "blocked"
     and not str(r.get("revert_reason") or "").startswith("NODISPATCH")),
    ("ruled_not_executed", "已裁·未执行", lambda r: str(r.get("status")) in ("ruled", "ruled_pending_execution")),
    ("open_unassigned", "待办·未派单", lambda r: str(r.get("status")) in ("open", "pending")
     and not str(r.get("dispatcher") or "").strip()),
    ("open_dispatched", "待办·已派未动", lambda r: str(r.get("status")) in ("open", "pending")
     and bool(str(r.get("dispatcher") or "").strip())),
    ("executed_not_closed", "已执行·未关单", lambda r: str(r.get("status")) in ("executed", "pending_close", "partial_done")),
    ("misc", "其它未终结", lambda r: True),
]


def load():
    rows = {}
    for line in open(REG, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("id"):
            rows[r["id"]] = r
    return rows


def age_days(r, today=None):
    today = today or datetime.date.today()
    for k in ("created_ts", "created", "created_at", "updated_ts"):
        s = str(r.get(k) or "")
        if len(s) >= 10 and s[:4].isdigit():
            try:
                return (today - datetime.date.fromisoformat(s[:10])).days
            except Exception:
                continue
    return None


def analyze():
    rows = load()
    active = {k: v for k, v in rows.items() if str(v.get("status")) not in TERMINAL}
    buckets = collections.OrderedDict()
    claimed = set()
    for key, label, pred in BUCKETS:
        hit = [v for k, v in active.items() if k not in claimed and pred(v)]
        for v in hit:
            claimed.add(v["id"])
        buckets[key] = {"label": label, "count": len(hit), "tasks": hit}
    today = datetime.date.today().isoformat()
    return {
        "total_tasks": len(rows),
        "active": len(active),
        "blocked": sum(1 for v in active.values() if str(v.get("status")) == "blocked"),
        "no_dispatcher": sum(1 for v in active.values() if not str(v.get("dispatcher") or "").strip()),
        "no_owner": sum(1 for v in active.values() if not str(v.get("owner_seat") or "").strip()),
        "no_acceptance": sum(1 for v in active.values() if not str(v.get("acceptance_criteria") or "").strip()),
        "closed_today": sum(1 for v in rows.values() if str(v.get("completed_ts") or "")[:10] == today),
        "created_today": sum(1 for v in rows.values() if str(v.get("created_ts") or "")[:10] == today),
        "updated_today": sum(1 for v in rows.values() if str(v.get("updated_ts") or "")[:10] == today),
        "buckets": {k: {"label": v["label"], "count": v["count"],
                        "ages": collections.Counter(age_days(t) for t in v["tasks"]).most_common(5),
                        "owners": collections.Counter(str(t.get("owner_seat") or "（空）") for t in v["tasks"]).most_common(6)}
                    for k, v in buckets.items()},
        "by_owner_plan": plan(buckets),
    }


def plan(buckets):
    """按 owner 汇总「该派/该催」的单，便于一次派单而不是 135 次。"""
    out = collections.defaultdict(lambda: {"tasks": [], "buckets": set()})
    for key, b in buckets.items():
        if key == "misc":
            continue
        for t in b["tasks"]:
            owner = str(t.get("owner_seat") or "（空）")
            out[owner]["tasks"].append(t["id"])
            out[owner]["buckets"].add(b["label"])
    return {k: {"count": len(v["tasks"]), "buckets": sorted(v["buckets"]), "tasks": sorted(v["tasks"])}
            for k, v in sorted(out.items(), key=lambda kv: -len(kv[1]["tasks"]))}


def render_md(d):
    L = [f"# 未终结单卡点盘点 · {datetime.date.today().isoformat()}", "",
         f"- 台账唯一任务 **{d['total_tasks']}**｜未终结 **{d['active']}**｜其中阻塞 **{d['blocked']}**",
         f"- 无派单方签名（dispatcher 空）**{d['no_dispatcher']}** / {d['active']}"
         f"（{d['no_dispatcher'] / max(d['active'], 1):.0%}）｜无 owner {d['no_owner']}"
         f"｜无验收标准 {d['no_acceptance']}",
         f"- 今日新建 **{d['created_today']}**｜今日关单 **{d['closed_today']}**"
         f"（关单才是推进的唯一判据；updated_ts 今日 {d['updated_today']} 多为批量改写，不算推进）", "",
         "## 卡点分桶", "", "| 桶 | 张数 | 年龄（天:张） | 主要 owner |", "|---|---|---|---|"]
    for k, v in d["buckets"].items():
        ages = " ".join(f"{a}:{n}" for a, n in v["ages"][:4])
        owners = " ".join(f"{o}:{n}" for o, n in v["owners"][:3])
        L.append(f"| {v['label']} | {v['count']} | {ages} | {owners} |")
    L += ["", "## 按 owner 的派单清单（一次派一批，不要 135 次）", "",
          "| owner | 张数 | 桶 | 单号（前 8） |", "|---|---|---|---|"]
    for owner, v in list(d["by_owner_plan"].items())[:20]:
        L.append(f"| {owner} | {v['count']} | {'/'.join(v['buckets'])} | {', '.join(v['tasks'][:8])} |")
    L += ["", "## 结论口径", "",
          "- 「无 dispatcher」= 这张单从来没有派单方签名 ⇒ 无法追责、无法催、无法统计派单率（TSK-DEC-0402 裁 A 起才强制）",
          "- 「NODISPATCH 阻塞」= 挂了但没人接，历史上被 blocked 状态掩盖成「在等」",
          "- 「ruled 未执行」= 总裁已裁、有 owner、但没人动 ⇒ 状态机缺「裁后执行」的驱动者"]
    return "\n".join(L) + "\n"


def strict_verdict(d):
    """「只进不出」告警。VP 2026-11-21 给了三个前提，缺一条就会变成「到处报警的门」：

      ① 只在工作日生效 —— 周末 0 关单是正常，周末误报的判据三天内会被所有人忽略
      ② 排除「全部在建单都阻塞」—— 若活跃单 100% 是 blocked/WAITSEAT，0 关单是「等外部」，不是失败
      ③ 默认只告警（rc=1），不阻断（rc=2）；连续 5 个工作日无误报后才考虑升级
         连续天数记在 reports/evidence/dispatch-strict.jsonl，供升级决策用（不自动升级）
    """
    import datetime as _dt
    today = _dt.date.today()
    rec = {"date": today.isoformat(), "created": d["created_today"], "closed": d["closed_today"]}
    reasons = []
    if d["created_today"] > 0 and d["closed_today"] == 0:
        if today.weekday() >= 5:   # ①
            reasons.append("周末不判（0 关单属正常）")
        blocked = d["buckets"]["blocked_nodispatch"]["count"] + d["buckets"]["blocked_other"]["count"]
        if blocked and blocked >= max(d["active"] - 0, 1):
            reasons.append("活跃单全部阻塞（等外部），不判")   # ②
        if not reasons:
            print(f"⚠️ STRICT: 今日新建 {d['created_today']} 张、关单 0 张 —— 只进不出（告警，不阻断）")
            rec["verdict"] = "warn"
            _strict_log(rec)
            return 1
        print(f"⏭ STRICT: 跳过 —— {'；'.join(reasons)}")
        rec["verdict"] = "skipped"
        _strict_log(rec)
        return 0
    rec["verdict"] = "ok"
    _strict_log(rec)
    return 0


def _strict_log(rec):
    """连续天数只记录、不自动升级：升级是人做的决定，不是脚本自己给自己放权。"""
    p = f"{BASE}/reports/evidence/dispatch-strict.jsonl"
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        rec = dict(rec, ts=datetime.datetime.now().astimezone().isoformat(timespec="seconds"))
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--md", action="store_true")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--strict", action="store_true",
                    help="硬判据：当日有新建但关单为 0 ⇒ 退出码 1（告警，非阻断）。"
                         "三个前提见 strict_verdict()：仅工作日、全阻塞时不算、默认只告警")
    a = ap.parse_args()
    d = analyze()
    if a.json:
        print(json.dumps(d, ensure_ascii=False, indent=1))
        return 0
    if a.plan:
        print(json.dumps(d["by_owner_plan"], ensure_ascii=False, indent=1))
        return 0
    if a.md:
        p = f"{BASE}/reports/dispatch-backlog-{datetime.date.today().strftime('%Y%m%d')}.md"
        open(p, "w", encoding="utf-8").write(render_md(d))
        print(p)
        return 0
    print(f"唯一任务 {d['total_tasks']}｜未终结 {d['active']}｜阻塞 {d['blocked']}")
    print(f"无 dispatcher {d['no_dispatcher']}/{d['active']}｜无 owner {d['no_owner']}｜无验收 {d['no_acceptance']}")
    print(f"今日新建 {d['created_today']}｜今日关单 {d['closed_today']}｜今日 updated {d['updated_today']}")
    for k, v in d["buckets"].items():
        print(f"  {v['label']:12s} {v['count']:4d}")
    if a.strict:
        return strict_verdict(d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
