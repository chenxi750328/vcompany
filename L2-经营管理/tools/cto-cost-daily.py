#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CTO 每日开销分析与优化（总裁 2026-11-26 11:48：作为定时任务，CTO 每天做）。

一条命令干完四件事，产出唯一一份日报：
  ① 账实对账   tools/usage-per-ag.py     本地 vs 官网（DeepSeek UTC / AutoDL 沪）
  ② TASK 分布  tools/usage-by-task.py    哪个 TASK 吃掉多少钱
  ③ 无效调用   tools/ineffective-rate.py K1/K2 双 5% 判定
  ④ 优化建议   按阈值自动生成（不是套话，每条带席名与数字）

产物：
  reports/usage/daily/cto-cost-<日期>.md     给人看
  reports/usage/cto-cost-latest.json         给看板/其他工具读
跑完在 data/chenxiaojiu/memory/recent.md 留一行（经 mem-write.py，禁裸写）。

用法：python3 tools/cto-cost-daily.py [--date 2026-11-26] [--days 4]
退出码：0 全绿 / 1 有红项（账面误差>10% 或 KPI 超标）
"""
import argparse, datetime, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY3 = sys.executable


def run(args, timeout=2400):
    try:
        r = subprocess.run([PY3] + args, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return 99, "执行失败：%s" % e


def jload(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default if default is not None else {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None, help="报表日（默认今天），统计昨日~今日")
    ap.add_argument("--days", type=int, default=4, help="对账回看天数")
    a = ap.parse_args()
    today = a.date or datetime.datetime.now().strftime("%Y-%m-%d")
    d0 = (datetime.datetime.strptime(today, "%Y-%m-%d") - datetime.timedelta(days=a.days - 1)).strftime("%Y-%m-%d")
    red = []

    rc1, out1 = run(["tools/usage-per-ag.py", "--from", d0, "--to", today])
    rc2, out2 = run(["tools/usage-by-task.py", "--from", d0, "--to", today, "--top", "5"])
    rc3, out3 = run(["tools/ineffective-rate.py", "--from", d0, "--to", today])
    _ = rc3  # 全席退出码不直接当红项；红项在下面按 TOP3 判定

    s = jload(os.path.join(ROOT, "reports/usage/per-ag-summary.json"))
    bt = jload(os.path.join(ROOT, "reports/usage/by-task.json"))
    kpi = jload(os.path.join(ROOT, "reports/usage/ineffective.json"))

    L = ["# CTO 每日开销分析与优化 · %s" % today, "",
         "> 区间 %s ~ %s ｜ 自动生成于 %s ｜ 数据源 usage-per-ag / usage-by-task / ineffective-rate" %
         (d0, today, datetime.datetime.now().strftime("%Y-%m-%d %H:%M")), ""]

    # ① 对账
    L += ["## 1 账实对账（本地 vs 官网）", "", "| 天 | 官网 | 我们输入 | 官网输入 | 输入误差 | 我们金额 | 官网金额 | 金额误差 | 说明 |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in (s.get("unified") or [])[-12:]:
        f = lambda v, u="": "—" if v is None else ("%.2f%s" % (v, u))
        L.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            r["day"], r["source"],
            ("%.1fM" % (r["ours_in"] / 1e6)) if r.get("ours_in") else "—",
            ("%.1fM" % (r["off_in"] / 1e6)) if r.get("off_in") else "—",
            ("%.1f%%" % r["err_in"]) if r.get("err_in") is not None else "—",
            ("¥%.2f" % r["ours_cost"]) if r.get("ours_cost") is not None else "—",
            ("¥%.2f" % r["off_cost"]) if r.get("off_cost") is not None else "—",
            ("%.1f%%" % r["err_cost"]) if r.get("err_cost") is not None else "—",
            (r.get("note") or "")[:36]))
    for r in (s.get("unified") or []):
        if r.get("err_cost") is not None and r["err_cost"] > 10 and r["source"] == "DeepSeek":
            red.append("%s DeepSeek 金额误差 %.1f%%" % (r["day"], r["err_cost"]))

    # TOP3 口径（总裁 2026-11-26 12:16：只分析 TOP3，非 TOP 的一律不报）
    _ag_tok = {}
    for r in (bt.get("rows") or []):
        k = (r["ag"], r["clone"])
        _ag_tok[k] = _ag_tok.get(k, 0) + r["tokens"]
    TOP3 = [k for k, _ in sorted(_ag_tok.items(), key=lambda x: -x[1])[:3]]

    # ② TOP 花费
    rows = [r for r in (bt.get("rows") or []) if r["task"] != "(未归属)"]
    L += ["", "## 2 TOP3 钱花在哪个 TASK", "",
          "| TASK | AG/分身 | tokens | 调用 | 单次token | 上下文max | 唤醒 | 失败 | 标题 |",
          "|---|---|---|---|---|---|---|---|---|"]
    _t3 = [x for x in rows if (x["ag"], x["clone"]) in TOP3]
    for r in _t3[:7]:
        L.append("| %s | %s/%s | %.1fM | %d | %d | %.0fK | %d | %d | %s |" % (
            r["task"], r["ag"], r["clone"], r["tokens"] / 1e6, r["calls"], r["tok_per_call"],
            r["ctx_max"] / 1000, r["wake"], r["errors"], (r["title"] or "")[:28]))

    # ③ KPI
    L += ["", "## 3 TOP3 无效调用率（目标 ≤5%）", "",
          "| AG/分身 | 排名 | K1 无效调用 | K2 无效轮次 | 调用 | 轮次 | 失败 | 空转+守夜 | 判定 |",
          "|---|---|---|---|---|---|---|---|---|"]
    _kpi = {(r["ag"], r["clone"]): r for r in (kpi.get("rows") or [])}
    for i, k in enumerate(TOP3):
        r = _kpi.get(k)
        if not r:
            continue
        if not r["pass"]:
            red.append("TOP#%d %s/%s 无效调用超标 K1 %.1f%% / K2 %.1f%%" % (i + 1, r["ag"], r["clone"], r["k1"], r["k2"]))
        L.append("| %s/%s | #%d | %.1f%% | %.1f%% | %d | %d | %d | %d | %s |" % (
            r["ag"], r["clone"], i + 1, r["k1"], r["k2"], r["calls"], r["turns"], r["errors"],
            r["idle"] + r["wake_nop"], "✅" if r["pass"] else "❌"))

    # ④ 优化建议（阈值驱动，带席名与数字）
    tips = []
    for r in (kpi.get("rows") or []):
        if (r["ag"], r["clone"]) not in TOP3:
            continue
        if r["k1"] > 5:
            tips.append("%s/%s：K1 %.1f%%，失败 %d 次 ⇒ 失败后先读错误原文再改，禁止盲改（目标 K1 ≤5%%）"
                        % (r["ag"], r["clone"], r["k1"], r["errors"]))
        if r["k2"] > 5:
            tips.append("%s/%s：K2 %.1f%%，空转+守夜 %d 轮 ⇒ 唤醒只读增量、合并定时器（目标 K2 ≤5%%）"
                        % (r["ag"], r["clone"], r["k2"], r["idle"] + r["wake_nop"]))
    _t3rows = [x for x in rows if (x["ag"], x["clone"]) in TOP3]
    if _t3rows:
        w = _t3rows[0]
        if w["wake"] > 5:
            tips.append("TOP1 任务 %s 唤醒 %d 轮、单次 %.0fK ⇒ 请裁类改「有新裁决才醒」，上下文瘦身到 40K 内"
                        % (w["task"], w["wake"], w["ctx_max"] / 1000))
        if w["errors"] > 10:
            tips.append("TOP1 任务 %s 失败 %d 次 ⇒ 先写「判据→检查脚本→期望值」三件套再动手" % (w["task"], w["errors"]))
    na = sum(r["tokens"] for r in (bt.get("rows") or []) if r["task"] == "(未归属)")
    tot = sum(r["tokens"] for r in (bt.get("rows") or []))
    if tot and na / tot > 0.2:
        tips.append("未归属 token %.0f%% ⇒ 派单未带 TASK 号，先修流程" % (na / tot * 100))
    if not tips:
        tips.append("无红项：账实误差与 KPI 均在阈值内，保持。")

    L += ["", "## 4 TOP3 优化措施（自动生成，执行人 CTO 当日跟进）", ""] + ["%d. %s" % (i + 1, t) for i, t in enumerate(tips)]
    # ⑥ 唤醒预算（TOP3）：循环调度条数 × 频率 → 预计每天被唤醒次数
    wb = {"rows": []}
    try:
        _sc = jload(os.path.join(os.path.expanduser("~"), ".dsh-02/storages/schedule.json"))
        _cl = {}
        for _x in (jload(os.path.join(ROOT, "config/agnet/clones.json")).get("clones") or []):
            if _x.get("sid_current"):
                _cl[_x["sid_current"]] = (_x.get("seat"), _x.get("clone_id"))
        _agg = {}
        for _k, _v in ((_sc.get("tables") or {}).get("tasks") or {}).items():
            _r = _v.get("record") or {}
            _key = _cl.get(_v.get("sessionId", ""), (None, None))
            if _key[0] is None:
                continue
            _a = _agg.setdefault(_key, {"recurring": 0, "oneshot": 0, "per_day": 0.0})
            if _r.get("everySeconds"):
                _a["recurring"] += 1
                _a["per_day"] += 86400.0 / float(_r["everySeconds"])
            else:
                _a["oneshot"] += 1
        wb = {"rows": [{"seat": k[0], "clone": k[1], "recurring": v["recurring"],
                        "oneshot": v["oneshot"], "per_day": round(v["per_day"], 1)} for k, v in _agg.items()]}
        wb["rows"].sort(key=lambda x: -x["per_day"])
        json.dump(wb, open(os.path.join(ROOT, "reports/usage/wake-budget.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    except Exception as _e:
        wb = {"rows": [], "error": str(_e)}
    L += ["", "## 6 唤醒预算（TOP3，预算 ≤5 轮/天/TASK）", "",
          "| AG/分身 | 循环调度 | 一次性调度 | 预计唤醒/天 | 判定 |", "|---|---|---|---|---|"]
    for r in (wb.get("rows") or []):
        if (r["seat"], r["clone"]) not in TOP3:
            continue
        L.append("| %s/%s | %d | %d | %.1f | %s |" % (r["seat"], r["clone"], r["recurring"], r["oneshot"],
                                                      r["per_day"], "✅" if r["per_day"] <= 5 else "❌"))

    # ⑦ 效果观测：今天 vs 基线（11-23~26），只看 TOP3
    bl = jload(os.path.join(ROOT, "reports/usage/baseline.json")).get("kpi") or {}
    L += ["", "## 7 效果观测（今日 vs 基线 %s）" % (jload(os.path.join(ROOT, "reports/usage/baseline.json")).get("range") or "-"), "",
          "| AG/分身 | K1 今日 | K1 基线 | Δ | K2 今日 | K2 基线 | Δ | 失败 今日/基线 | 结论 |",
          "|---|---|---|---|---|---|---|---|---|"]
    _bend = (jload(os.path.join(ROOT, "reports/usage/baseline.json")).get("range") or ["", ""])[1]
    if today <= _bend:
        L += ["| — | 观测窗口未开始：基线截至 %s，措施于 %s 上线，明日起才能对比 |  |  |  |  |  |  |  |  |"
              % (_bend, datetime.datetime.now().strftime("%m-%d %H:%M"))]
    for k in TOP3 if today > _bend else []:
        r = _kpi.get(k); b = bl.get("%s/%s" % k)
        if not r or not b:
            continue
        d1, d2 = r["k1"] - b["k1"], r["k2"] - b["k2"]
        arrow = lambda d: ("↓%.1f" % abs(d)) if d < -0.2 else (("↑%.1f" % d) if d > 0.2 else "≈")
        L.append("| %s/%s | %.1f%% | %.1f%% | %s | %.1f%% | %.1f%% | %s | %d/%d | %s |" % (
            k[0], k[1], r["k1"], b["k1"], arrow(d1), r["k2"], b["k2"], arrow(d2),
            r["errors"], b["errors"],
            "改善" if (d1 < -0.2 or d2 < -0.2) else ("恶化" if (d1 > 0.2 or d2 > 0.2) else "持平")))
    L += ["", "> 观测口径：同区间同判据复算（tools/ineffective-rate.py）；基线取 11-23~26 四天。",
          "> 已落地措施：CTO 巡检 2h→4h（schedule-db192a4a，预计唤醒 12→6 次/天）。"]

    L += ["", "## 5 红项汇总", ""] + (["- " + x for x in red] if red else ["- 无"])
    L += ["", "---", "判据出处：`tools/ineffective-rate.py`（K1/K2 定义）、`tools/usage-by-task.py`（TASK 归属）、`tools/usage-per-ag.py`（账实对账）。"]

    outdir = os.path.join(ROOT, "reports/usage/daily")
    os.makedirs(outdir, exist_ok=True)
    md = "\n".join(L) + "\n"
    p = os.path.join(outdir, "cto-cost-%s.md" % today)
    open(p, "w", encoding="utf-8").write(md)
    json.dump({"date": today, "range": [d0, today], "red": red, "tips": tips,
               "kpi": kpi.get("rows", [])[:10], "top_tasks": rows[:5]},
              open(os.path.join(ROOT, "reports/usage/cto-cost-latest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    subprocess.run([PY3, os.path.join(ROOT, "tools/mem-write.py"), "--clone", "DP", "--scope", "seat", "--prepend",
                    "--text", "## %s｜CTO 每日开销分析\n- 日报 reports/usage/daily/cto-cost-%s.md；红项 %d 条；建议 %d 条。\n- %s\n"
                    % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), today, len(red), len(tips),
                       "；".join(tips[:2])[:200])], cwd=ROOT, capture_output=True)
    print(" 日报 %s ｜ 红项 %d ｜ 建议 %d" % (p, len(red), len(tips)))
    # ★ 2026-11-29T16:1x：原来"有红项"返回 1 —— 借用了"出错"的码。
    #   本仓 rc 阶梯：0 绿 / 3 有发现(FINDINGS) / 10 重复 / 20 真缺陷 / 21 覆盖不足 / 22 不可判 / 23 分母不可信。
    #   "有红项"是**发现了问题**，不是**我没跑成**；两者共用一个出口 ⇒ 单元永远显 failed，人也就不看了。
    raise SystemExit(3 if red else 0)


if __name__ == "__main__":
    main()
