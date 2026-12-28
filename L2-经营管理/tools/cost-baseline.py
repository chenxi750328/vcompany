#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cost-baseline.py —— 成本基线：**两本账**（token 账 / 钱账），按 TASK / FT / AG 三维。

总裁 2026-11-30T10:4x 口径（原话要点）：
  · 成本按「输入 / 输入命中 / 输出」**加权**计算；
  · 本地 QW 的钱账为 0（只有电费），但 **token 账里本地一样有值**；
  · 所以要**算两笔账**：TOKENs 的账 + 钱的账；
  · 业务优化是**整个系统**的优化：token 有效产出与钱都是目标，因为优化过程中
    会调整「本地 QW ↔ 付费 API」的**配比** ⇒ 必须把配比与两本账一起报，否则无法比较方案。

## 复用（不重写）
扫描器**只有一份** = tools/usage-attrib.py 的 `scan()`（它已按轮把 TSK 号/系统注入/调度唤醒分好类）。
本件只在它的输出上做三维聚合 + 两本账，**不再自带第二份 zstd 解析**。
（2026-11-30 10:42 总裁：「这脚本原来就有为何又重写啊」——上一版我确实重写了一份扫描器，已删。）

## 用法
  python3 tools/cost-baseline.py --from 2026-11-24 --to 2026-11-30 [--md PATH] [--json] [--top N]
自证：python3 tools/_test-cost-baseline.py
"""
import argparse
import collections
import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def scanner():
    return _mod("usage_attrib", os.path.join(ROOT, "tools/usage-attrib.py"))


# ---------------- 单价（唯一真源 config/pricing.json） ----------------
MODEL_ALIAS = {
    "DeepSeek-V4.1-Flash-1017": "deepseek-flash",
    "deepseek-v4-flash": "deepseek-flash",
    "deepseek-flash-1017": "deepseek-flash",
}


def canon_model(model):
    """只做**已声明**的别名归一；未声明的模型一律原样返回（随后明确报"无此模型"）。"""
    return MODEL_ALIAS.get(str(model or ""), str(model or ""))


def load_pricing(p=None):
    p = p or os.path.join(ROOT, "config/pricing.json")
    if not os.path.exists(p):
        return None, "config/pricing.json 不存在 ⇒ 钱账不可算"
    return json.load(open(p, encoding="utf-8")), ""


def price_of(pricing, model):
    """→ (per_million{hit,miss,out} | None, 来源 or 原因)。**缺真源一律 None，禁止估算。**"""
    if not pricing:
        return None, "无单价表"
    m = (pricing.get("models") or {}).get(canon_model(model))
    if not m:
        return None, "单价表无此模型：%s" % model
    p = m.get("cny_per_million") or {}
    if p:
        hit = p["hit"] if "hit" in p else p.get("in")
        miss = p["miss"] if "miss" in p else p.get("in")
        return {"hit": hit, "miss": miss, "out": p.get("out")}, (m.get("source") or "pricing.json")
    return None, "订阅/本地（%s）⇒ 无按量单价；%s" % (m.get("kind"), m.get("source") or "")


def money(tok, per_million):
    """输入命中 / 输入 / 输出 **三档加权**（总裁口径）。缺任一档单价 ⇒ None。"""
    if not per_million:
        return None
    v = [per_million.get("hit"), per_million.get("miss"), per_million.get("out")]
    if any(x is None for x in v):
        return None
    return (tok["hit"] * v[0] + tok["miss"] * v[1] + tok["out"] * v[2]) / 1_000_000.0


def electricity(pricing, model, tok):
    """本地电费 = 功率 × 耗时 × 电价。**输入与输出分别按 prefill / decode 速度计**（两段耗时不同）。

    tok 接受 {"hit","miss","out"}（推荐）或整数（只算输出）。
    参数必须来自价表（gpu_watts / cny_per_kwh / prefill_tokens_per_sec / decode_tokens_per_sec），
    缺任一 ⇒ None + 点名缺哪个（**不估算、不套默认值**）。
    """
    if isinstance(tok, int):
        tok = {"hit": 0, "miss": 0, "out": tok}
    m = ((pricing or {}).get("models") or {}).get(canon_model(model)) or {}
    e = m.get("electricity") or {}
    need = ("gpu_watts", "cny_per_kwh", "prefill_tokens_per_sec", "decode_tokens_per_sec")
    miss = [k for k in need if e.get(k) in (None, 0)]
    if miss:
        return None, "电费参数未给定（%s）⇒ 本地钱账不可算" % "/".join(miss)
    secs = (tok["hit"] + tok["miss"]) / float(e["prefill_tokens_per_sec"]) + tok["out"] / float(e["decode_tokens_per_sec"])
    kwh = float(e["gpu_watts"]) * secs / 3600.0 / 1000.0
    return kwh * float(e["cny_per_kwh"]), "电费=功率×(输入/prefill速 + 输出/decode速)×电价（pricing.json）"


# ---------------- 归属 ----------------
def task_index():
    """TASK → 卡文本（title/ref/note/doc 末行胜）。FT 只从卡自己写的内容里取，不猜。"""
    out = {}
    p = os.path.join(ROOT, "data/task-registry.jsonl")
    if not os.path.exists(p):
        return out
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        tid = r.get("id") or r.get("task_id")
        if tid:
            out[str(tid)] = " ".join(str(r.get(k) or "") for k in ("title", "subject", "ref", "note", "doc"))
    return out


def ft_of(titles, tid, re_mod):
    if not tid or str(tid).startswith("[") or tid == "(未归属)":
        return ""
    hay = titles.get(tid) or tid
    fts = re_mod.findall(r"FT-[A-Z0-9][A-Z0-9-]{2,}", hay)
    return fts[0] if fts else ""


# ---------------- 聚合 ----------------
def blank():
    return {"req": 0, "turns": 0, "hit": 0, "miss": 0, "out": 0, "tasks": set()}


def aggregate(stat, titles, re_mod):
    by = {k: collections.defaultdict(blank) for k in ("task", "ft", "ag")}
    for k, v in stat.items():
        # scan(byday=False) 键 = (seat, clone, cat)；byday=True 键 = (day, seat, clone, cat)
        seat, clone, cat = (k[1], k[2], k[3]) if len(k) == 4 else (k[0], k[1], k[2])
        task = cat if str(cat).startswith("TSK-") else "(未归属)"
        ft = ft_of(titles, task, re_mod) or "(无 FT)"
        for dim, key in (("task", task), ("ft", ft), ("ag", "%s/%s" % (seat, clone))):
            b = by[dim][key]
            b["req"] += v.get("req", 0)
            b["turns"] += v.get("turns", 0)
            for k in ("hit", "miss", "out"):
                b[k] += v.get(k, 0)
            if task != "(未归属)":
                b["tasks"].add(task)
    return by


def rows_of(bag):
    out = []
    for key, b in bag.items():
        tok = {"hit": b["hit"], "miss": b["miss"], "out": b["out"]}
        out.append({"key": key, "req": b["req"], "turns": b["turns"], "tokens": tok,
                    "tokens_total": sum(tok.values()), "n_tasks": len(b["tasks"])})
    return sorted(out, key=lambda x: -x["tokens_total"])


def totals(stat):
    t = blank()
    for v in stat.values():
        t["req"] += v.get("req", 0)
        t["turns"] += v.get("turns", 0)
        for k in ("hit", "miss", "out"):
            t[k] += v.get(k, 0)
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="dfrom", required=True)
    ap.add_argument("--to", dest="dto", required=True)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--md", default=None)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--api-model", default="deepseek-flash",
                    help="钱账按哪个 API 档计价（用于「同样这批 token 换成付费 API 要多少钱」）")
    ap.add_argument("--local-model", default="qwen3.8:27b-local",
                    help="本地档键名（钱账=电费；token 账照常计）")
    a = ap.parse_args()

    import re
    ua = scanner()
    pricing, perr = load_pricing()
    stat = ua.scan(a.dfrom, a.dto, ua.clones(), False)
    if not stat:
        print("rc=22 未测到：窗口 %s~%s 内没有可归因的轮" % (a.dfrom, a.dto))
        return 22
    titles = task_index()
    by = aggregate(stat, titles, re)
    tot = totals(stat)
    tok = {"hit": tot["hit"], "miss": tot["miss"], "out": tot["out"]}
    api_per, api_src = price_of(pricing, a.api_model)
    api_cost = money(tok, api_per)
    loc_cost, loc_note = electricity(pricing, a.local_model, tok)

    res = {"range": [a.dfrom, a.dto],
           "ledger_token": {"hit": tok["hit"], "miss": tok["miss"], "out": tok["out"],
                            "total": sum(tok.values()), "req": tot["req"], "turns": tot["turns"]},
           "ledger_money": {"all_as_api_cny": api_cost, "api_model": a.api_model,
                            "api_unit_price": api_per, "price_source": api_src,
                            "local_electricity_cny": loc_cost, "local_note": loc_note,
                            "local_model": a.local_model},
           "dims": {k: rows_of(by[k]) for k in by},
           "pricing_error": perr}
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0

    T = lambda n: "%.1fM" % (n / 1e6)
    L = ["# 成本基线（两本账）· %s ~ %s" % (a.dfrom, a.dto), "",
         "> 扫描器复用 `tools/usage-attrib.py`（**同一份**，本件不另解析会话日志）。",
         "> **账A · token**：输入命中(cacheRead) / 输入(input) / 输出(output) 三档；本地与 API 都计。",
         "> **账B · 钱**：API 档按三档加权（%s）；本地档只有电费（参数缺失 ⇒ null，不估算）。"
         % a.api_model, "",
         "## 账A · token（不分本地/API）", "",
         "| 项 | 值 |", "|---|---|",
         "| 请求 | %d |" % tot["req"], "| 轮 | %d |" % tot["turns"],
         "| 输入命中 | %s |" % T(tok["hit"]), "| 输入 | %s |" % T(tok["miss"]),
         "| 输出（有效产出） | %s |" % T(tok["out"]),
         "| 合计 | %s |" % T(sum(tok.values())),
         "| 输出占合计 | %.2f%% |" % (100.0 * tok["out"] / max(sum(tok.values()), 1)), "",
         "## 账B · 钱（同一批 token 的两种口径）", "",
         "| 口径 | 金额 | 说明 |", "|---|---|---|",
         "| 全部按 %s 计 | %s | 三档加权，单价来自 pricing.json |"
         % (a.api_model, ("¥%.2f" % api_cost) if api_cost is not None else "null"),
         "| 全部按本地 %s 计 | %s | %s |"
         % (a.local_model, ("¥%.2f" % loc_cost) if loc_cost is not None else "null", loc_note), ""]
    if api_cost is not None:
        L += ["> **配比旋钮**：把这批 token 从本地挪到 %s，边际成本 = ¥%.2f；反过来省下的就是它。"
              % (a.api_model, api_cost), ""]
    for dim, label in (("task", "TASK"), ("ft", "FT"), ("ag", "AG")):
        L += ["## 按 %s（TOP %d，token 账）" % (label, a.top), "",
              "| 名 | 请求 | 命中 | 输入 | 输出 | 合计 |", "|---|---|---|---|---|---|"]
        for r in res["dims"][dim][:a.top]:
            L.append("| %s | %d | %s | %s | %s | %s |"
                     % (r["key"], r["req"], T(r["tokens"]["hit"]), T(r["tokens"]["miss"]),
                        T(r["tokens"]["out"]), T(r["tokens_total"])))
        L.append("")
    md = "\n".join(L)
    if a.md:
        os.makedirs(os.path.dirname(a.md), exist_ok=True)
        open(a.md, "w", encoding="utf-8").write(md + "\n")
        print("写入 %s（%d 字节）" % (a.md, os.path.getsize(a.md)))
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
