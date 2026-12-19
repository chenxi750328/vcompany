#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""关单漏斗 + TOP1 指标（关单数 / 成本）：钱花出去了，单子卡在哪一格。

总裁 2026-12-01T10:1x：「最大的问题是钱花了 TASK 没有关闭，这个原因要找到毛病解决。
否则再优化也没有卵用，无法收敛。TOP1 的目标是 TASK 关闭数/成本。」

口径：
  五格漏斗（每格都是**卡的末态**，末态胜）：
    ① 全部任务 ② 未关 ③ 未关且验收标准齐全（AC） ④ 未关且有**执行证据**（evidence/entry 非空）
    ⑤ 已关（closed/done）
  ⇒ 「卡在哪」= 相邻两格的差：②-④ = 缺证据；④ 里没有 verified_by_ag = 缺第二席核验。
  成本：¥ = 请求数 × 单价（与 cost-opt-hourly 同一单价来源，不自己发明）。
  TOP1 指标 = 关单数 / ¥（越低越好）＋ 关单数/天（目标 ≥3）。
"""
import json, os, sys, datetime, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data", "task-registry.jsonl")
METRICS = os.path.join(ROOT, "reviews-site", "data", "ag-interface-metrics.json")
CLOSED = ("closed", "done", "cancelled", "canceled", "withdrawn", "rejected")


def load_last(path):
    last = {}
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        tid = r.get("id") or r.get("task_id")
        if tid:
            last[tid] = r
    return last


def s(r, k):
    return str(r.get(k) or "").strip()


def main():
    last = load_last(REG)
    tot = len(last)
    op = [r for r in last.values() if s(r, "status").lower() not in CLOSED]
    closed = [r for r in last.values() if s(r, "status").lower() in ("closed", "done")]
    ac = [r for r in op if s(r, "acceptance_criteria")]
    ev = [r for r in ac if s(r, "evidence") or s(r, "entry")]
    verified = [r for r in ev if s(r, "verified_by_ag")]
    print("[关单漏斗] ① 全部 %d → ② 未关 %d → ③ 未关·有AC %d → ④ 未关·有AC·有证据 %d → ⑤ 已关 %d"
          % (tot, len(op), len(ac), len(ev), len(closed)))
    print("           卡点：②→③ 缺AC %d 张｜③→④ 缺证据 %d 张｜④ 内缺第二席核验 %d 张｜④ 已可核验 %d 张"
          % (len(op) - len(ac), len(ac) - len(ev), len(ev) - len(verified), len(verified)))

    # 成本（同一单价：metrics 里的 cny_per_req；
    # Hmm 单价若缺则用 0.0146 并标注）
    price = 0.0146
    p_src = "兜底 0.0146"
    try:
        m = json.load(open(METRICS, encoding="utf-8"))
        p = ((m.get("turns") or {}).get("totals") or {}).get("cny_per_req")
        if p:
            price = float(p); p_src = "metrics cny_per_req"
    except Exception:
        pass
    req7 = None
    try:
        m = json.load(open(METRICS, encoding="utf-8"))
        req7 = ((m.get("turns") or {}).get("totals") or {}).get("req")
    except Exception:
        pass
    print("[单价] ¥%.4f/请求（%s）" % (price, p_src))

    # 关单速率（按 closed 时间戳近 7 日）
    today = datetime.date.today()
    byday = collections.Counter()
    for r in closed:
        for k in ("closed_ts", "closed_at", "updated_ts", "ts"):
            v = s(r, k)
            if v:
                byday[v[:10]] += 1
                break
    days = [(today - datetime.timedelta(days=i)).isoformat() for i in range(7, 0, -1)]
    n7 = sum(byday[d] for d in days)
    print("[关单] 近 7 日 %d 张（%.2f 张/天；目标 ≥3）｜%s" % (n7, n7 / 7.0, " ".join("%s=%d" % (d[5:], byday[d]) for d in days)))
    if req7:
        cost7 = req7 * price
        print("[TOP1 指标] 关单/成本 = %d 张 / ¥%.2f（7 日窗口）= **¥%.2f/张**（越低越好）" % (n7, cost7, cost7 / max(n7, 1)))
        print("            同一窗口：%d 请求 × ¥%.4f" % (req7, price))
    else:
        print("[TOP1 指标] 未测到：metrics 里没有 turns.totals.req（先跑 ag-interface-metrics.py --slow）")

    # 谁卡住最多（未关·缺证据）
    c = collections.Counter(s(r, "owner_seat") or "(无)" for r in ac if not (s(r, "evidence") or s(r, "entry")))
    print("[缺证据 TOP6 owner] " + "｜".join("%s %d" % (k, v) for k, v in c.most_common(6)))
    age = collections.Counter()
    for r in op:
        v = s(r, "created_ts")[:10]
        try:
            d = (today - datetime.date.fromisoformat(v)).days
        except Exception:
            age["未知"] += 1
            continue
        age["0-1天" if d <= 1 else "2-3天" if d <= 3 else "4-7天" if d <= 7 else "8-14天" if d <= 14 else ">14天"] += 1
    print("[未关年龄] " + "｜".join("%s %d" % (k, age[k]) for k in ("0-1天", "2-3天", "4-7天", "8-14天", ">14天", "未知") if age[k]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
