#!/usr/bin/env python3
"""_test-cost-opt-hourly.py —— 成本优化每小时监控的判据自证（总裁 2026-11-30 17:1x 令）

每条带反例：绝对值/相对值分子分母搞错时，这里必须先红。
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("coh", os.path.join(ROOT, "tools", "cost-opt-hourly.py"))
coh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(coh)

ok = bad = 0


def chk(name, cond, detail=""):
    global ok, bad
    if cond:
        ok += 1
        print("  ✅ %s｜%s" % (name, detail))
    else:
        bad += 1
        print("  ❌ %s｜%s" % (name, detail))


def mk(req=2000, cny=40.0, turns=200, idle=20, days=2, hours=24,
       msgs=1000, dup=50, dup_rate=0.05, unclosed=5, unclosed_rate=0.005,
       pending=10, stale=3, created=100, closed=4):
    return {
        "collected_at": "2026-11-30T17:00:00", "code": 3,
        "window": {"hours": hours, "since": "2026-11-29T17:00:00"},
        "chats": {"messages": msgs, "dup_messages": dup, "dup_rate": dup_rate,
                  "unclosed": unclosed, "unclosed_rate": unclosed_rate, "states": {}},
        "digest": {"pending": pending, "stale_over_45min": stale, "oldest_age_min": 90},
        "tasks": {"tasks_total": 1600, "created_in_window": created, "closed_in_window": closed},
        "turns": {"window": {"from": "2026-11-29", "to": "2026-11-30"},
                  "totals": {"turns": turns, "req": req, "tools": req * 0.9,
                             "idle_turns": idle, "idle_rate": round(idle / turns, 4),
                             "hit": 1, "miss": 1, "out": 1, "cny": cny,
                             "cny_per_req": round(cny / req, 5)},
                  "seats": [{"seat": "A/x", "turns": 100, "req": 300, "tools": 290,
                             "idle_turns": 5, "idle_rate": 0.05, "req_per_turn": 3.0,
                             "cny": cny / 2}]},
        "findings": [],
    }


TASKS = {"total": 1665, "open": 1000, "by_status": {}, "by_owner": {}}
TC = {"tasks": 460, "total_cny": 900.0, "p10": 0.10, "p50": 0.50, "p90": 3.0, "max": 27.79,
      "cny_per_task_mean": 2.0}

print("== ① 绝对值按**慢面自己的天数**折日（不是乘快面天数）")
h = coh.hourly(mk(req=2000, cny=40.0, days=2), TASKS, TC)
chk("①-1 消息/天 = req/2 = 1000", h["absolute"]["msgs_per_day"] == 1000,
    "msgs/day=%s" % h["absolute"]["msgs_per_day"])
chk("①-2 ¥/天 = 40/2 = 20", abs(h["absolute"]["cny_per_day"] - 20.0) < 0.01,
    "cny/day=%s" % h["absolute"]["cny_per_day"])
chk("①-3 ¥/周 = 20×7 = 140", abs(h["absolute"]["cny_per_week"] - 140.0) < 0.01,
    "cny/week=%s" % h["absolute"]["cny_per_week"])
chk("①-4 反例：若误乘快面天数会得 2000（本判据必须不是 2000）",
    h["absolute"]["msgs_per_day"] != 2000, "ok")

print("== ② 相对值：¥/单 与「每在办单每天」两个分母都印，不许只挑一个")
# 关单来自快面（24h 窗口）⇒ 关单/天 = 4/1 = 4；¥/天来自慢面（2 天）⇒ 20；两者都已折日，才可比
chk("②-1 ¥/单 = 20 ÷ 4 = 5（两个分母都折成「每天」后才相除）", abs(h["relative"]["cny_per_task"] - 5.0) < 0.01,
    "cny/task=%s closed/day=%s" % (h["relative"]["cny_per_task"], h["relative"]["closed_per_day"]))
chk("②-2 每在办单每天 = 20/1000 = 0.02", abs(h["relative"]["cny_per_open_task_day"] - 0.02) < 1e-6,
    "cny/open·day=%s" % h["relative"]["cny_per_open_task_day"])
h0 = coh.hourly(mk(closed=0), TASKS, TC)
chk("②-3 关单=0 ⇒ ¥/单 = None（不许除零，也不许给 0）",
    h0["relative"]["cny_per_task"] is None, "cny/task=%s" % h0["relative"]["cny_per_task"])

print("== ③ 理论上限：未关闭单 × 单件成本；压缩上限 = 1 − need/week")
c = h["ceiling"]
chk("③-1 need_low = 1000×0.10 = 100", abs(c["need_cny_low"] - 100.0) < 0.01, str(c["need_cny_low"]))
chk("③-2 need_mid = 1000×0.50 = 500", abs(c["need_cny_mid"] - 500.0) < 0.01, str(c["need_cny_mid"]))
chk("③-3 周流水少于中位口径 ⇒ 压缩上限 None（不许报可再省）",
    c["headroom_pct"] is None, "headroom_pct=%s" % c["headroom_pct"])
h2 = coh.hourly(mk(req=7000, cny=700.0), TASKS, TC)   # 350/天 ⇒ 2450/周 > 500
chk("③-4 周流水 > 中位口径 ⇒ 上限 = (1−500/2450)×100 ≈ 79.6%",
    abs((h2["ceiling"]["headroom_pct"] or 0) - 79.6) < 0.2, "headroom=%s" % h2["ceiling"]["headroom_pct"])

print("== ④ 瓶颈按可省 ¥ 排序，且每条都带钱")
b = h["bottlenecks"]
chk("④-1 冗余 50 条 ⇒ 可省 = 50×每请求成本 > 0",
    any(x["kind"] == "冗余投递" and x["saving_cny"] > 0 for x in b), str([x["kind"] for x in b])[:80])
chk("④-2 降序（第一个最大）", all(b[i]["saving_cny"] >= b[i + 1]["saving_cny"] for i in range(len(b) - 1)),
    "降序 ok")
chk("④-3 巨轮判据只在 请求/轮 > 目标 时出现", all("巨轮" not in x["kind"] for x in b),
    "席位请求/轮=3.0 不应入榜")
h3 = coh.hourly(mk(), TASKS, TC)
h3["ceiling"] = h3["ceiling"]
mm = mk()
mm["turns"]["seats"][0]["req_per_turn"] = 20.0
mm["turns"]["seats"][0]["turns"] = 100
b3 = coh.hourly(mm, TASKS, TC)["bottlenecks"]
chk("④-4 请求/轮=20 ⇒ 入榜，(20−8)×100×单价 > 0",
    any(x["kind"].startswith("巨轮") and x["saving_cny"] > 0 for x in b3),
    str([x for x in b3 if x["kind"].startswith("巨轮")])[:90])

print("== ⑤ 判定：绝对值与相对值分开挂，缺测量写「未测到」不许写「达标」")
j = coh.judge(h)
j0 = coh.judge(h0)     # 关单=0 ⇒ ¥/单 为 None
chk("⑤-1 缺 ¥/单 ⇒ 该行 state=未测到（不是「未达标」也不是「达标」）",
    all(x["state"] == "未测到" for x in j0 if x["name"].startswith("¥/单")),
    str([(x["name"], x["state"]) for x in j0 if x["name"].startswith("¥/单")]))
chk("⑤-2 冗余率 5% ≤ 目标 5% ⇒ 达标", any(x["name"].startswith("冗余率") and x["state"] == "达标" for x in j), "ok")
chk("⑤-3 abs/rel 两类都出现在判定表", {x["kind"] for x in j} == {"abs", "rel"}, str({x["kind"] for x in j}))

print("== ⑥ 未测到：慢面缺 token ⇒ 绝对值 None、判定写未测到（不是 0，不是达标）")
m_no = mk()
m_no["turns"]["totals"].pop("cny")
m_no["turns"]["totals"].pop("cny_per_req")
h_no = coh.hourly(m_no, TASKS, TC)
chk("⑥-1 缺 ¥ 时 ¥/天 = None", h_no["absolute"]["cny_per_day"] is None,
    "cny/day=%s" % h_no["absolute"]["cny_per_day"])
chk("⑥-2 判定行写「未测到」而非 0",
    all(x["state"] == "未测到" for x in coh.judge(h_no) if x["name"].startswith("¥/周")),
    str([(x["name"], x["state"]) for x in coh.judge(h_no) if x["name"].startswith("¥/周")]))
@staticmethod
def _unused():
    return None

print("== ⑦ 未关闭 TASK 的定义：closed/done/rejected 都不算（否则上限被低估）")
import tempfile
_t = tempfile.mkdtemp()
_p = os.path.join(_t, "reg.jsonl")
import json as _j
with open(_p, "w", encoding="utf-8") as f:
    for tid, st in [("T1", "open"), ("T2", "closed"), ("T3", "done"), ("T4", "rejected"), ("T5", "blocked")]:
        f.write(_j.dumps({"id": tid, "status": st, "owner_seat": "A"}) + "\n")
o = coh.open_tasks(_p)
chk("⑦ 5 单里未关闭=2（T1 open + T5 blocked）", o["open"] == 2, "open=%s by_status=%s" % (o["open"], o["by_status"]))

print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(0 if bad == 0 else 1)
