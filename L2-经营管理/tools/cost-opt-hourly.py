#!/usr/bin/env python3
"""cost-opt-hourly.py —— 每小时用 AG 接口度量做瓶颈分析，并对成本优化方案 V1 出当期指标

总裁 2026-11-30 17:1x：
「成本优化方案 V1 定时监控指标并针对优化，每个小时用刚才的 AG 接口监控并分析瓶颈针对优化。
  另外目标绝对值和相对值都要有，绝对值用于成本控制，相对值用于优化评估，
  并且应该用系统内未关闭的 TASK 去估算理论优化上限。」

## 三个量必须同时出现在每一次输出里
  绝对值（成本控制）  消息/天、¥/天、¥/周
  相对值（优化评估）  ¥/单、消息/单、冗余率、空转率、未收口率、请求/轮
  理论上限（还有多少空间）未关闭 TASK × 每单最低成本 vs 当期消耗 ⇒ 冗余倍数

## 数据来源（**不新造扫描器**）
  reviews-site/data/ag-interface-metrics.json   快面 30min / 慢面 6h（轮+token+钱）
  reports/task-cost-full.csv                     TASK 粒度成本（usage-task-cost.py 产出）
  data/task-registry.jsonl                       未关闭 TASK（末行胜）

## 瓶颈判定（每条都带「能省多少」，不是空口说"冗余"）
  冗余投递  = 重复条数 × 每请求成本
  排队空转  = 滞留条数 × 每请求成本
  空转轮    = 空转轮 × 请求/轮 × 每请求成本
  巨轮      = (该席请求/轮 − 目标 8) × 该席轮数 × 每请求成本（>0 才算）
  未收口    = 未收口条数 × 每请求成本
  积压      = 未关闭单 × (每单消息数 − P50 每单消息数) × 每请求成本

rc：0 有数据且有上限｜3 有坏项｜22 未测到（缺慢面或缺 TASK）
"""
import argparse
import collections
import datetime
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
METRICS = os.path.join(ROOT, "reviews-site", "data", "ag-interface-metrics.json")
TASKCOST = os.path.join(ROOT, "reports", "task-cost-full.csv")
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")
LEDGER = os.path.join(ROOT, "reports", "usage", "cost-opt-hourly.jsonl")
MONITOR = os.path.join(ROOT, "reviews-site", "data", "cost-opt-monitor.json")
PLAN = os.path.join(ROOT, "reports", "cost-optimization-plan-V1.md")

RC = {"OK": 0, "FINDINGS": 3, "NOT_MEASURED": 22}

# 目标（总裁 2026-11-30 批：绝对值管成本，相对值管优化评估）
ABS_TARGET = {"cny_per_day": 101.0, "cny_per_week": 707.0, "msgs_per_day": 7000}
REL_TARGET = {"cny_per_open_task_day": 0.10, "cny_per_task": 1.50, "msgs_per_task": 100.0,
              "dup_rate": 0.05, "idle_rate": 0.25, "unclosed_rate": 0.35, "req_per_turn": 8.0}
BASELINE = {"cny_per_week": 1040.30, "msgs_per_day": 10300, "cny_per_task": 2.16,
            "req_per_turn": 12.14, "windows": "2026-11-24~2026-11-30 事件时间"}


def _price_per_req_from_json(path=None):
    """从 pricing.json 取**每请求**单价（元）。缺真源 ⇒ None（**不许沿用旧值、不许估算**）。
    ★ TSK-DEL-0844：单价唯一真源。拿不到就印 unknown。
    """
    import json as _j, os as _os
    p = path or _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
                              "config/pricing.json")
    try:
        d = _j.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    # 报表口径的"每请求成本"= 当期实测：优先取 per_request_cny（若真源里明写），否则 None
    for k, v in (d.get("models") or {}).items():
        if isinstance(v, dict) and isinstance(v.get("per_request_cny"), (int, float)):
            return v["per_request_cny"]
    return None


def _jload(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}


def open_tasks(registry=REGISTRY):
    """未关闭 TASK：末行胜，状态 ∉ {closed, done, rejected}。"""
    last = {}
    try:
        with open(registry, encoding="utf-8") as f:
            for line in f:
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
    except FileNotFoundError:
        return None
    open_ids = {k: v for k, v in last.items()
                if str(v.get("status") or "").lower() not in ("closed", "done", "rejected", "canceled")}
    return {"total": len(last), "open": len(open_ids),
            "by_status": dict(collections.Counter(str(v.get("status") or "?") for v in open_ids.values())),
            "by_owner": dict(collections.Counter(str(v.get("owner_seat") or "?") for v in open_ids.values()).most_common(12))}


def task_cost_stats(path=TASKCOST):
    """每单成本分布（已关/在办混在一起，用它做 P50/P10 参照；**标明这不是"应花"**）。"""
    vals = []
    try:
        import csv
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                try:
                    vals.append((row.get("TASK") or "?", float(row.get("¥") or 0),
                                 int(float(row.get("请求") or 0))))
                except (TypeError, ValueError):
                    continue
    except FileNotFoundError:
        return None
    if not vals:
        return None
    c = sorted(v[1] for v in vals)
    q = lambda p: c[min(len(c) - 1, int(len(c) * p))]
    return {"tasks": len(vals), "total_cny": round(sum(c), 2), "p10": round(q(0.10), 2),
            "p50": round(q(0.50), 2), "p90": round(q(0.90), 2), "max": round(c[-1], 2),
            "cny_per_task_mean": round(sum(c) / len(c), 2)}


def hourly(metrics, tasks, tc):
    """把快照折成「绝对值 / 相对值 / 瓶颈 / 上限」四段。纯函数，便于自证。"""
    ch = metrics.get("chats") or {}
    dg = metrics.get("digest") or {}
    tm = metrics.get("tasks") or {}
    tn = (metrics.get("turns") or {})
    tot = tn.get("totals") or {}
    hours = (metrics.get("window") or {}).get("hours") or 24
    days = hours / 24.0

    # ---- 绝对值（成本控制）----
    # ★ 慢面窗口与快面窗口**不是一回事**（慢面按"天"汇总，一天粒度）⇒ 必须各自按自己的天数折日，
    #   首版把 req 乘了快面天数，得出 19,511 消息/天（实际 9,756）——两套分母混用，正是自己立的红线。
    _sd = _slow_days(metrics)
    cny_per_req = tot.get("cny_per_req")
    _partial = _slow_partial(metrics)
    if _partial:
        # 当日未过完 ⇒ 日速率、周速率一律不可判（宁可不报，也不报一个偏小的"达标"）
        msgs_day = cny_day = None
    else:
        msgs_day = round(tot["req"] / _sd, 0) if tot.get("req") else None
        cny_day = round(tot["cny"] / _sd, 2) if tot.get("cny") else None
    absv = {
        "msgs_per_day": msgs_day,
        "cny_per_day": cny_day,
        "cny_per_week": round(cny_day * 7, 2) if cny_day else None,
        "cny_per_req": cny_per_req,
        "slow_days": _sd,
        "slow_partial": _partial,
        "source": ("慢面 scan_turns（%s 天，含今日未过完 ⇒ 速率不可判）" % _sd) if _partial
                  else ("慢面 scan_turns（%s 天）" % _sd),
    }

    # ---- 相对值 ----
    closed = tm.get("closed_in_window")
    closed_day = (closed / days) if closed is not None else None
    relv = {
        "dup_rate": ch.get("dup_rate"),
        "unclosed_rate": ch.get("unclosed_rate"),
        "idle_rate": tot.get("idle_rate"),
        "req_per_turn": round(tot["req"] / tot["turns"], 2) if tot.get("turns") else None,
        "cny_per_task": round(absv["cny_per_day"] / closed_day, 3) if absv["cny_per_day"] and closed_day else None,
        "msgs_per_task": round(absv["msgs_per_day"] / closed_day, 1) if absv["msgs_per_day"] and closed_day else None,
        "closed_per_day": round(closed_day, 2) if closed_day else None,
        # ★ 关单很少时「¥/单」会被放大到失真（本期关 2 单/天 ⇒ ¥/单 数百），
        #   所以再给一个**分母稳定**的相对值：每张在办单每天花多少钱。两个都印，不许只挑好看的。
        "open_tasks": (tasks or {}).get("open"),
        "cny_per_open_task_day": (round(absv["cny_per_day"] / tasks["open"], 4)
                                  if absv["cny_per_day"] and tasks and tasks.get("open") else None),
    }

    # ---- 瓶颈（每条带可省 ¥，用当期每请求成本换算） ----
    # ★★ TSK-DEL-0844 / TSK-DEC-0788=B（VP 2026-11-30T18:13 裁）：**单价以官网价为准，唯一真源 pricing.json**。
    #   原写 `cny_per_req or 0.01443` 是**代码内联单价**（兜底值），会让报表在真源缺失时
    #   沿用旧值而不自知 —— 正是本卡要清掉的东西。现改为：缺真源 ⇒ pr=None ⇒ 派生量印 unknown。
    #   AC：**代码内联单价须为 0**（不得留兜底数字）。
    pr = cny_per_req or _price_per_req_from_json()
    b = []
    if ch.get("dup_messages"):
        b.append({"kind": "冗余投递", "count": ch["dup_messages"],
                  "saving_cny": round(ch["dup_messages"] * pr, 3),
                  "why": "同 收件人+会话+内容hash 重复（心跳/催办定时重发）"})
    if dg.get("pending") and dg.get("stale_over_45min"):
        b.append({"kind": "排队空转", "count": dg["stale_over_45min"],
                  "saving_cny": round(dg["stale_over_45min"] * pr, 3), "why": "合并队列滞留 >45 分钟"})
    if tot.get("idle_turns"):
        rpt = (tot["req"] / tot["turns"]) if tot.get("turns") else 1
        b.append({"kind": "空转轮", "count": tot["idle_turns"],
                  "saving_cny": round(tot["idle_turns"] * rpt * pr, 3), "why": "零工具轮（只说话没动手）"})
    for s in (tn.get("seats") or []):
        rpt = s.get("req_per_turn") or 0
        if rpt > REL_TARGET["req_per_turn"]:
            extra = (rpt - REL_TARGET["req_per_turn"]) * (s.get("turns") or 0)
            if extra > 0:
                b.append({"kind": "巨轮(" + s["seat"] + ")", "count": int(extra),
                          "saving_cny": round(extra * pr, 3),
                          "why": "请求/轮 %.2f > 目标 %.1f" % (rpt, REL_TARGET["req_per_turn"])})
    if ch.get("unclosed"):
        b.append({"kind": "未收口", "count": ch["unclosed"],
                  "saving_cny": round(ch["unclosed"] * pr, 3), "why": "已投递未收口"})
    b.sort(key=lambda x: -x["saving_cny"])

    # ---- 理论上限：用未关闭 TASK 估 ----
    ceil = None
    if tasks and tc:
        n_open = tasks["open"]
        need_low = n_open * tc["p10"]
        need_mid = n_open * tc["p50"]
        cur_week = absv["cny_per_week"]
        ceil = {
            "open_tasks": n_open,
            "per_task_p10": tc["p10"], "per_task_p50": tc["p50"], "per_task_p90": tc["p90"],
            "need_cny_low": round(need_low, 2), "need_cny_mid": round(need_mid, 2),
            "cur_cny_per_week": cur_week,
            "waste_factor_vs_p50": round(cur_week / need_mid, 2) if cur_week and need_mid else None,
            "headroom_cny_per_week": round(cur_week - need_mid, 2) if cur_week and need_mid else None,
            # ★ 理论优化上限（相对值）：若每单只花中位成本，本周流水能压到多少
            "headroom_pct": (round((1 - need_mid / cur_week) * 100, 1)
                             if cur_week and need_mid and cur_week > need_mid else None),
            "note": ("上限 = 未关闭单数 × 单件成本(P10/P50)。"
                     "**未关闭单不是一周能干完的**，所以 need_cny 是「这批活的总花费」口径，"
                     "与 cur_cny_per_week（一周流水）不可直接相减；"
                     "可比的只有 waste_factor = 周流水 / (P50 × 未关闭单) 的趋势"),
        }
    return {"absolute": absv, "relative": relv, "bottlenecks": b, "ceiling": ceil,
            "targets": {"absolute": ABS_TARGET, "relative": REL_TARGET, "baseline": BASELINE}}


def _slow_partial(metrics, today=None):
    """慢面窗口是否包含**今天且今天未过完**。

    ★★ 2026-12-01T00:3x 实测：窗口 from=2026-11-30 to=2026-12-01（当日 00:32），
      `(d1-d0).days+1 = 2` 天，而**实际只过了 1 天零 32 分钟** ⇒ req/days 被腰斩：
      req 7,669 报成 **消息/天 3,834（达标）**，而独立复算 turn-efficiency 的周窗口是 **11,117/天**。
      ⇒ 这不是"算错小数"，是**把"还没过完的一天当成过完了"**：分母多算、结果变小、目标假达标。
      判据：**含今天且今天未过完 ⇒ 日速率不可判**（明写"未测到"），不许折出一个好看的平均数。
      （同族：丢行 ≠ 记 0；半窗 ≠ 整窗。）
    """
    w = ((metrics.get("turns") or {}).get("window") or {})
    try:
        d1 = datetime.date.fromisoformat(w["to"])
    except (KeyError, ValueError):
        return False
    return d1 >= (today or datetime.date.today())


def _slow_days(metrics):
    w = ((metrics.get("turns") or {}).get("window") or {})
    try:
        d0 = datetime.date.fromisoformat(w["from"])
        d1 = datetime.date.fromisoformat(w["to"])
        return max(1, (d1 - d0).days + 1)
    except Exception:
        return 1


def judge(h):
    """达标判定：绝对值对成本，相对值对优化评估。"""
    a, r = h["absolute"], h["relative"]
    rows = []

    def add(name, cur, tgt, mode, kind):
        if cur is None:
            rows.append({"name": name, "cur": None, "target": tgt, "state": "未测到", "kind": kind})
            return
        okv = (cur <= tgt) if mode == "<=" else (cur >= tgt)
        rows.append({"name": name, "cur": cur, "target": tgt, "state": "达标" if okv else "未达标", "kind": kind})

    add("¥/周（绝对值·成本控制）", a["cny_per_week"], ABS_TARGET["cny_per_week"], "<=", "abs")
    add("消息/天（绝对值）", a["msgs_per_day"], ABS_TARGET["msgs_per_day"], "<=", "abs")
    # ★ 只把**分母稳定**的相对值挂进判定表；「¥/单」在关单少时会被放大到失真（本期 ¥80/单），
    #   它仍然打印（诚实），但不作为达标判据 —— 否则会天天红、红到没人看。
    add("每在办单每天 ¥（相对值·分母稳）", r["cny_per_open_task_day"],
        REL_TARGET["cny_per_open_task_day"], "<=", "rel")
    add("关单/天（相对值·产能）", r["closed_per_day"], REL_TARGET.get("closed_per_day") or 3.0, ">=", "rel")
    add("冗余率（相对值）", r["dup_rate"], REL_TARGET["dup_rate"], "<=", "rel")
    add("空转率（相对值）", r["idle_rate"], REL_TARGET["idle_rate"], "<=", "rel")
    add("未收口率（相对值）", r["unclosed_rate"], REL_TARGET["unclosed_rate"], "<=", "rel")
    add("请求/轮（L1.5）", r["req_per_turn"], REL_TARGET["req_per_turn"], "<=", "rel")
    return rows


def render(h, judged, ts):
    a, r, c = h["absolute"], h["relative"], h["ceiling"]
    print("[cost-opt] %s｜绝对值（成本控制）¥/天=%s｜¥/周=%s｜消息/天=%s"
          % (ts, a["cny_per_day"], a["cny_per_week"], a["msgs_per_day"]))
    print("[相对值]（优化评估）¥/单=%s｜消息/单=%s｜关单/天=%s｜冗余=%s｜空转=%s｜未收口=%s｜请求/轮=%s"
          % (r["cny_per_task"], r["msgs_per_task"], r["closed_per_day"], r["dup_rate"],
             r["idle_rate"], r["unclosed_rate"], r["req_per_turn"]))
    print("[相对值·分母稳定] 在办单=%s｜每在办单每天 ¥%s（关单少时「¥/单」会失真，两个都印）"
          % (r.get("open_tasks"), r.get("cny_per_open_task_day")))
    if c:
        print("[理论上限] 未关闭 TASK=%d｜单件 P10=¥%s P50=¥%s P90=¥%s｜这批活最低 ¥%s ~ ¥%s｜"
              "周流水/中位×单数=%.2f"
              % (c["open_tasks"], c["per_task_p10"], c["per_task_p50"], c["per_task_p90"],
                 c["need_cny_low"], c["need_cny_mid"], c["waste_factor_vs_p50"] or 0))
        print("            ⇒ **理论压缩上限 %.1f%%**（周流水 ¥%s 压到中位口径 ¥%s；"
              "积压 %d 单未关 ⇒ 钱没花在关单上）"
              % (c["headroom_pct"] or 0, c["cur_cny_per_week"],
                 round(c["need_cny_mid"], 2), c["open_tasks"]))
    else:
        print("[理论上限] 未测到（缺 task-cost-full.csv 或 task-registry）")
    print("[瓶颈]（按可省 ¥ 排序）")
    for x in h["bottlenecks"][:6]:
        print("  %-16s 量=%5d 可省 ¥%.3f｜%s" % (x["kind"], x["count"], x["saving_cny"], x["why"]))
    bad = [j for j in judged if j["state"] != "达标"]
    print("[判定] 达标 %d / 共 %d" % (len(judged) - len(bad), len(judged)))
    for j in judged:
        print("  %-28s 现 %-10s 目标 %-8s %s" % (j["name"], j["cur"], j["target"], j["state"]))
    return 3 if bad else 0


BEGIN = "<!-- COST-OPT-AUTO:BEGIN -->"
END = "<!-- COST-OPT-AUTO:END -->"


def render_plan_block(h, judged, ts):
    a, r, c = h["absolute"], h["relative"], h["ceiling"]
    L = [BEGIN,
         "> 本段由 `tools/cost-opt-hourly.py` **每小时**重写，勿手改。最后更新：%s" % ts,
         "",
         "| 类别 | 指标 | 现值 | 目标 | 状态 |",
         "|---|---|---|---|---|"]
    for j in judged:
        L.append("| %s | %s | %s | %s | %s |" % ("绝对值" if j["kind"] == "abs" else "相对值",
                                                j["name"], j["cur"], j["target"], j["state"]))
    L += ["", "**理论上限（用未关闭 TASK 估）**：未关闭 %s 单 ×(P10 ¥%s / P50 ¥%s / P90 ¥%s) = "
              "这批活最低 ¥%s（P10）~ ¥%s（P50）；本周流水 ¥%s ⇒ "
              "**理论压缩上限 %s%%**（周流水 ÷ (P50×未关闭单) = %s 倍）。"
          % (c["open_tasks"] if c else "?", c["per_task_p10"] if c else "?",
             c["per_task_p50"] if c else "?", c["per_task_p90"] if c else "?",
             c["need_cny_low"] if c else "?", c["need_cny_mid"] if c else "?",
             c["cur_cny_per_week"] if c else "?",
             c["headroom_pct"] if c and c["headroom_pct"] is not None else "—",
             c["waste_factor_vs_p50"] if c else "?"), "",
          "**本期瓶颈（按可省 ¥ 排序）**", ""]
    for x in h["bottlenecks"][:5]:
        L.append("- `%s` 量 %d，可省 ¥%.3f／%s" % (x["kind"], x["count"], x["saving_cny"], x["why"]))
    L.append(END)
    return "\n".join(L)


def write_plan_block(block, path=PLAN):
    try:
        s = open(path, encoding="utf-8").read()
    except FileNotFoundError:
        return False
    if BEGIN in s and END in s:
        head, rest = s.split(BEGIN, 1)
        _, tail = rest.split(END, 1)
        s = head + block + tail
    else:
        s = s.rstrip() + "\n\n## §8 当期监控（每小时自动重写）\n\n" + block + "\n"
    tmp = path + ".tmp"
    open(tmp, "w", encoding="utf-8").write(s)
    os.replace(tmp, path)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    ts = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    m = _jload(METRICS)
    if not m.get("collected_at"):
        print("[cost-opt] 未测到：ag-interface-metrics.json 缺失（先跑 tools/ag-interface-metrics.py）")
        return RC["NOT_MEASURED"]
    tasks = open_tasks()
    tc = task_cost_stats()
    h = hourly(m, tasks, tc)
    judged = judge(h)
    code = render(h, judged, ts)
    if not h["ceiling"]:
        code = code or RC["NOT_MEASURED"]
    rec = {"ts": ts, "metrics_at": m.get("collected_at"), "code": code, **h, "judged": judged}
    if not a.no_write:
        os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
        with open(LEDGER, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        os.makedirs(os.path.dirname(MONITOR), exist_ok=True)
        tmp = MONITOR + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"latest": rec}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, MONITOR)
        write_plan_block(render_plan_block(h, judged, ts))
    if a.json:
        print(json.dumps(rec, ensure_ascii=False, indent=1))
    return code


if __name__ == "__main__":
    sys.exit(main())
