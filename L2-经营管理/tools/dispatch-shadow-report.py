#!/usr/bin/env python3
"""dispatch-shadow-report.py — 0410 影子期三数（VP 2026-11-22 01:5x 钉死）

① 7 天 Σwould_dispatch（按日拆）
② 被拦主因 top3 + 各类计数
③ would_dispatch 里最终真被人工投/关的比例（判对率代理指标）
   口径：某条 would_dispatch 判定后，若出现 ①sent.jsonl 里该 task 的新 sent_at > 判定 ts
        或 ②台账该 task 在判定 ts 之后有新状态事件（taskstore events）⇒ 记为「影子判对」

必须写清的口径（否则第七天会被误读）：
  影子期 sent.jsonl 应为空/不新增 ⇒ ③ 的「真投」分支必然 0，
  这不代表规则失效，是设计要求；判对率主要靠台账状态变化那一支。

用法：python3 tools/dispatch-shadow-report.py [--days 7] [--since 2026-11-22]
"""
import collections, datetime, json, os, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = "/home/cx/dptest"
SHADOW = os.path.join(ROOT, "data", "dispatch", "shadow.jsonl")
SENT = os.path.join(ROOT, "data", "dispatch", "sent.jsonl")


def parse(ts):
    if not ts:
        return None
    try:
        return datetime.datetime.fromisoformat(str(ts).replace("+0800", "+08:00").replace("Z", "+00:00"))
    except Exception:
        return None


def load_jsonl(p):
    out = []
    if not os.path.exists(p):
        return out
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out


def main():
    ap = _UP()
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--since", default=None)
    a = ap.parse_args()
    rows = [r for r in load_jsonl(SHADOW) if r.get("decision") != "meta_note"]
    if a.since:
        cut = parse(a.since)
    else:
        cut = datetime.datetime.now().astimezone() - datetime.timedelta(days=a.days)
    rows = [r for r in rows if (parse(r.get("ts")) or cut) >= cut]

    by_day = collections.defaultdict(lambda: collections.Counter())
    gate = collections.Counter()
    dec = collections.Counter()
    for r in rows:
        d = (r.get("ts") or "")[:10]
        dec[r.get("decision")] += 1
        by_day[d][r.get("decision")] += 1
        if r.get("decision") in ("would_skip", "would_triage"):
            gate[str(r.get("gate"))] += 1

    # ③ 判对率代理
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import taskstore
    sent = load_jsonl(SENT)
    sent_by_task = collections.defaultdict(list)
    for s in sent:
        sent_by_task[str(s.get("task_id"))].append(parse(s.get("sent_at")))
    checked = {"would_dispatch": 0, "hit_by_sent": 0, "hit_by_state_change": 0, "no_evidence": 0}
    for r in rows:
        if r.get("decision") != "would_dispatch":
            continue
        tid, ts = r.get("task_id"), parse(r.get("ts"))
        if not tid or not ts:
            continue
        checked["would_dispatch"] += 1
        if any(t and t > ts for t in sent_by_task.get(tid, [])):
            checked["hit_by_sent"] += 1
            continue
        ev = taskstore.effective(tid) if hasattr(taskstore, "effective") else {}
        changed = False
        for e in (ev.get("events") or []) if isinstance(ev, dict) else []:
            et = parse(e.get("ts"))
            if et and et > ts and e.get("ev") not in ("owner", "migrate", "migrate-carry", "registry-sync"):
                changed = True
                break
        if changed:
            checked["hit_by_state_change"] += 1
        else:
            checked["no_evidence"] += 1

    out = {
        "window": {"since": cut.isoformat(timespec="seconds"), "rows": len(rows)},
        "① would_dispatch_by_day": {d: dict(c) for d, c in sorted(by_day.items())},
        "② gate_top3": gate.most_common(3),
        "② gate_all": dict(gate.most_common()),
        "decision_totals": dict(dec),
        "③ shadow_precision_proxy": checked,
        "口径声明": ("影子期 sent.jsonl 不新增是设计要求（零投递）；"
                     "③ 的 hit_by_sent 恒 0 属预期，判对率以 hit_by_state_change 为准。"),
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
