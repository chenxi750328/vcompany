#!/usr/bin/env python3
"""usage-per-ag.py — 资源看板 TOKEN 统计（总裁 2026-11-26 09:42 六项要求）

要求 → 实现对应：
  ① 按本地每个 AG 统计          → 会话日志 message.usage + clones.json(sid↔席位/分身)
  ② 按后端（provider）统计      → 同一条 message 的 source.provider/model
  ③ 粒度 = 输入命中/未命中/输出 → usage.cacheReadTokens(命中) / inputTokens(未命中) / outputTokens(输出)
  ④ 每 provider 与官网误差<10%  → 与 reports/deepseek-official.json 的 dsh2 key 按 UTC 日对账
  ⑤ 按天统计 + 时间筛选         → --from/--to（UTC 日，与官网账单同口径）
  ⑥ 按本地 AG 开销排序          → 输出按 cost 降序

为什么用 message.usage 而不用 routes.json 的累计值：
  routes 的 inputTokens 是宿主插件的**累计上下文**，不是计费量；逐条 assistant/message 的
  usage 才是 provider 返回的真实计量（唯一带 cacheReadTokens 的字段）。见 tools/token-attrib.py 口径说明。

产物：
  reports/usage/per-ag.jsonl          每行 = 天 × AG × provider × {hit,miss,out,unit_price,cost}
  reports/usage/scan-cache/<sid>.json 会话级扫描缓存（按 mtime+size 失效）

用法：
  python3 tools/usage-per-ag.py
  python3 tools/usage-per-ag.py --from 2026-11-20 --to 2026-11-26
  python3 tools/usage-per-ag.py --json
"""
import argparse
import collections
import datetime
import glob
import json
import os
import subprocess
import sys

ROOT = "/home/cx/dptest"
# 两套 DSH_HOME 共用一个 DEEPSEEK_API_KEY：0.2(主) + 0.1(27 个会话)，都要扫，否则与账单对不上
# 递归匹配，不假设目录名形态。2026-11-26 实测：要求 session-<id>/ 目录 只命中 268/597，
# 漏掉的 329 个在 --home-cx-dptest--/<uuid>/ 这类目录下 ⇒ 少算 55% 的用量（总裁指出 11-25/26 不准的真因）
SESS_GLOBS = ["/home/cx/.dsh-02/sessions/**/session*.jsonl.zstd",
              "/home/cx/.dsh/sessions/**/session*.jsonl.zstd"]
CLONES = os.path.join(ROOT, "config/agnet/clones.json")
OFFICIAL = os.path.join(ROOT, "reports/deepseek-official.json")
OUT = os.path.join(ROOT, "reports/usage/per-ag.jsonl")
CACHE = os.path.join(ROOT, "reports/usage/scan-cache")

LOCAL_PROVIDERS = {"strata", "ollama", "autodl", "autodl-t1", "autodl-t2", "autodl-flash", "local"}
SUBSCRIPTION = {"cursor", "cursor-sdk", "cursor-bridge", "openrouter"}


def jdump(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, ensure_ascii=False)


def sid_to_ag():
    d = json.load(open(CLONES, encoding="utf-8"))
    out = {}
    for c in d.get("clones") or []:
        sid = (c.get("sid_current") or "").replace("session-", "")
        if sid:
            role = (c.get("role") or "").split("（")[0].strip() or "?"
            out[sid] = (c.get("seat") or c.get("clone_id"), c.get("clone_id"), role)
    return out


def scan_session(path):
    """→ {day: {provider/model: {hit,miss,out,calls}}}，UTC 日切（与官网账单同口径）"""
    sid = os.path.basename(os.path.dirname(path)).replace("session-", "")
    home = "0.1" if "/.dsh/" in path else "0.2"
    st = os.stat(path)
    cf = os.path.join(CACHE, f"{home}-{sid}.json")
    if os.path.exists(cf):
        try:
            c = json.load(open(cf, encoding="utf-8"))
            if (c.get("v") == 2 and c.get("mtime") == int(st.st_mtime)
                    and c.get("size") == st.st_size and "days_local" in c):
                return sid, c["days"], c["days_local"]
        except Exception:
            pass
    try:
        raw = subprocess.run(["zstd", "-dc", path], capture_output=True, timeout=300).stdout
    except Exception:
        return sid, {}, {}
    days = collections.defaultdict(
        lambda: collections.defaultdict(lambda: {"hit": 0, "miss": 0, "out": 0, "calls": 0}))
    days_local = collections.defaultdict(
        lambda: collections.defaultdict(lambda: {"hit": 0, "miss": 0, "out": 0, "calls": 0}))
    for line in raw.splitlines():
        if b'"usage"' not in line:
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("type") != "assistant/message":
            continue
        d = e.get("data") or {}
        u = d.get("usage") or {}
        # ★ 2026-11-30：原实现要求 usage 里必须有 cacheReadTokens，否则整条丢弃。
        #   实证（11-27 UTC）：这类行 256 条、inputTokens 合计 18.1M、outputTokens 0.5M 被静默漏掉，
        #   正是 per-ag 与 cost-baseline 差 +18.1M/+0.5M/+256 的全部来源。首次调用无缓存命中就长这样。⇒ 计费行不能丢。
        if not isinstance(u, dict):
            continue
        t = e.get("time") or 0
        if not t:
            continue
        day = datetime.datetime.fromtimestamp(t / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")
        day_l = (datetime.datetime.fromtimestamp(t / 1000, datetime.timezone.utc)
                 + datetime.timedelta(hours=8)).strftime("%Y-%m-%d")
        src = (d.get("message") or {}).get("source") or {}
        prov = (src.get("provider") if isinstance(src, dict) else None) or "?"
        model = (src.get("model") if isinstance(src, dict) else None) or "?"
        for store, key in ((days, day), (days_local, day_l)):
            b = store[key][f"{prov}/{model}"]
            b["hit"] += int(u.get("cacheReadTokens") or 0)
            b["miss"] += int(u.get("inputTokens") or 0)
            b["out"] += int(u.get("outputTokens") or 0)
            b["calls"] += 1
    days = {k: dict(v) for k, v in days.items()}
    days_local = {k: dict(v) for k, v in days_local.items()}
    jdump(cf, {"v": 2, "sid": sid, "mtime": int(st.st_mtime), "size": st.st_size,
               "days": days, "days_local": days_local})
    return sid, days, days_local


def official_by_day(keys_whitelist=("dsh2",)):
    """官方账单按 UTC 日聚合。只看 DSH 用的那把 key —— 平台账单含别的工具，口径不同。"""
    d = json.load(open(OFFICIAL, encoding="utf-8"))
    agg = collections.defaultdict(lambda: {"hit": 0, "miss": 0, "out": 0, "cost": 0.0})
    for key, k in (d.get("keys") or {}).items():
        if keys_whitelist and not any(w in key for w in keys_whitelist):
            continue
        for day, v in (k.get("days") or {}).items():
            if len(day) != 8:
                continue
            kk = f"{day[:4]}-{day[4:6]}-{day[6:8]}"
            a = agg[kk]
            a["hit"] += v.get("hit") or 0
            a["miss"] += v.get("miss") or 0
            a["out"] += v.get("out") or 0
            a["cost"] += v.get("cost") or 0.0
    return dict(agg)


def solve_prices(off, days=30):
    """用近 N 天官方账单最小二乘反推三档单价（元/百万 token）。
    cost = hit*a + miss*b + out*c，未知 a/b/c。比"单日反推"稳，且能把混合型号摊成一条混合价。"""
    ds = [d for d in sorted(off) if (off[d]["hit"] + off[d]["miss"] + off[d]["out"]) > 0][-days:]
    A = [[0.0] * 3 for _ in range(3)]
    b = [0.0] * 3
    for d in ds:
        x = [off[d]["hit"] / 1e6, off[d]["miss"] / 1e6, off[d]["out"] / 1e6]
        y = off[d]["cost"]
        for i in range(3):
            for j in range(3):
                A[i][j] += x[i] * x[j]
            b[i] += x[i] * y
    M = [A[i][:] + [b[i]] for i in range(3)]
    for i in range(3):
        p_ = max(range(i, 3), key=lambda r: abs(M[r][i]))
        M[i], M[p_] = M[p_], M[i]
        if not M[i][i]:
            return None
        for r in range(3):
            if r != i:
                f = M[r][i] / M[i][i]
                for c in range(i, 4):
                    M[r][c] -= f * M[i][c]
    sol = [M[i][3] / M[i][i] for i in range(3)]
    if any(v <= 0 for v in sol):
        return None
    return {"hit": round(sol[0], 5), "miss": round(sol[1], 5), "out": round(sol[2], 5),
            "basis_days": len(ds), "method": "官方账最小二乘(近%d天)" % len(ds)}


def _prices_from_pricing_json(model="deepseek-v4-pro", path=None):
    """读 config/pricing.json 的官网价（元/百万 token）。缺 ⇒ None（**不许估算、不许沿用旧值**）。
    ★ TSK-DEL-0844 / TSK-DEC-0788=B：单价唯一真源。"""
    import json as _j, os as _os
    p = path or _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
                              "config/pricing.json")
    try:
        d = _j.load(open(p, encoding="utf-8"))
        v = ((d.get("models") or {}).get(model) or {}).get("cny_per_million")
        if not isinstance(v, dict):
            return None
        return {"hit": v.get("hit"), "miss": v.get("miss"), "out": v.get("out"),
                "basis_days": 0,
                "method": "pricing.json 官网价（%s）" % (d.get("updated") or "日期未标")}
    except (OSError, ValueError):
        return None


def prices_from_official(off):
    # ★★ TSK-DEL-0844：**删掉硬编码兜底表**（原 `{"hit":0.0256,"miss":1.372,"out":5.164}`）——
    #   它就是"代码内联单价"，会让报表在缺真源时静默沿用 2026-11-26 的旧拟合值。
    #   现改为：先按官方账最小二乘；无账可拟合 ⇒ 读 pricing.json 官网价；**仍无 ⇒ unknown**（不猜、不沿用）。
    fit = solve_prices(off) or _prices_from_pricing_json() or {
        "hit": None, "miss": None, "out": None, "basis_days": 0,
        "method": "unknown：无官方账可拟合且 pricing.json 无该模型 ⇒ 不估算、不沿用旧值"}
    return {p: dict(fit) for p in ("deepseek-official", "deepseek-t1", "deepseek-t2")}, fit


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="dfrom")
    ap.add_argument("--to", dest="dto")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    today = datetime.datetime.utcnow().strftime("%Y-%m-%d")
    dfrom = a.dfrom or (datetime.datetime.utcnow() - datetime.timedelta(days=3)).strftime("%Y-%m-%d")
    dto = a.dto or today
    s2a = sid_to_ag()
    off = official_by_day()
    prices, fit = prices_from_official(off)

    rows, scanned = [], 0
    autodl_local = collections.defaultdict(lambda: {"hit": 0, "miss": 0, "out": 0, "calls": 0})
    all_paths = []
    for g in SESS_GLOBS:
        all_paths.extend(glob.glob(g, recursive=True))
    all_paths = [p for p in all_paths if ".bak" not in os.path.basename(p)]
    for p in all_paths:
        sid, days, days_local = scan_session(p)
        if not days:
            continue
        scanned += 1
        for _d, _models in (days_local or {}).items():
            for _mk, _v in _models.items():
                if _mk.split("/")[0] in ("autodl-t1", "autodl-t2", "autodl-flash", "autodl"):
                    for _f in ("hit", "miss", "out"):
                        autodl_local[_d][_f] += _v[_f]
                    autodl_local[_d]["calls"] += _v["calls"]
        seat, clone, role = s2a.get(sid, ("（未登记）", "（未登记）", "?"))
        for day, models in days.items():
            if day < dfrom or day > dto:
                continue
            for mk, v in models.items():
                prov = mk.split("/")[0]
                local = prov in LOCAL_PROVIDERS or prov in SUBSCRIPTION
                pr = ({"hit": 0.0, "miss": 0.0, "out": 0.0} if local
                      else (prices.get(prov) or prices["deepseek-official"]))
                cost = round(v["hit"] / 1e6 * pr["hit"] + v["miss"] / 1e6 * pr["miss"]
                             + v["out"] / 1e6 * pr["out"], 4)
                rows.append({"day": day, "ag": seat, "clone": clone, "role": role, "session": sid,
                             "provider": prov, "model": mk.split("/", 1)[1] if "/" in mk else "?",
                             "hit": v["hit"], "miss": v["miss"], "out": v["out"], "calls": v["calls"],
                             "unit_price": {"hit": pr["hit"], "miss": pr["miss"], "out": pr["out"]},
                             "cost": cost,
                             "price_source": "本地/订阅=0" if local else "官方账反推",
                             "source": "message.usage(会话日志)"})
    with open(OUT, "w", encoding="utf-8") as f:
        for r in sorted(rows, key=lambda x: (x["day"], x["ag"], -x["cost"])):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    by_role = collections.defaultdict(lambda: {"hit": 0, "miss": 0, "out": 0, "cost": 0.0, "calls": 0,
                                               "ag": "", "clone": ""})
    by_ag = collections.defaultdict(lambda: {"hit": 0, "miss": 0, "out": 0, "cost": 0.0, "calls": 0})
    by_prov = collections.defaultdict(lambda: {"hit": 0, "miss": 0, "out": 0, "cost": 0.0})
    by_dayp = collections.defaultdict(lambda: {"hit": 0, "miss": 0, "out": 0})
    by_prov_day = collections.defaultdict(lambda: {"cost": 0.0})
    for r in rows:
        b = by_ag[r["ag"]]
        b["hit"] += r["hit"]; b["miss"] += r["miss"]; b["out"] += r["out"]
        b["cost"] += r["cost"]; b["calls"] += r["calls"]
        rr = by_role[(r["clone"], r["role"])]
        rr["hit"] += r["hit"]; rr["miss"] += r["miss"]; rr["out"] += r["out"]
        rr["cost"] += r["cost"]; rr["calls"] += r["calls"]
        rr["ag"] = r["ag"]
        q = by_prov[r["provider"]]
        q["hit"] += r["hit"]; q["miss"] += r["miss"]; q["out"] += r["out"]; q["cost"] += r["cost"]
        bp = by_prov_day[(r["day"], r["provider"])]
        bp["cost"] += r["cost"]
        dp = by_dayp[(r["day"], r["provider"])]
        dp["hit"] += r["hit"]; dp["miss"] += r["miss"]; dp["out"] += r["out"]


    # ── ③ 每天本地 TOP3 + 瓶颈/浪费分析 ─────────────────────────
    per_day_ag = collections.defaultdict(lambda: collections.defaultdict(
        lambda: {"hit": 0, "miss": 0, "out": 0, "cost": 0.0, "calls": 0, "role": ""}))
    for r in rows:
        _b = per_day_ag[r["day"]][r["clone"]]
        _b["hit"] += r["hit"]; _b["miss"] += r["miss"]; _b["out"] += r["out"]
        _b["cost"] += r["cost"]; _b["calls"] += r["calls"]; _b["role"] = r["role"]

    def metrics(b):
        calls = max(1, b["calls"])
        tin = b["hit"] + b["miss"]
        return {"hit_ratio": round(b["hit"] / tin, 4) if tin else None,
                "in_per_call": int(tin / calls),
                "out_per_call": int(b["out"] / calls),
                "out_ratio": round(b["out"] / tin, 5) if tin else None,
                "cost": round(b["cost"], 4)}

    top3 = []
    waste = []
    for day in sorted(per_day_ag):
        # 有花钱的日子按钱排；全是本地免费的日子按 token 量排（否则 TOP3 全是 ¥0 没意义）
        _has_cost = any(v["cost"] > 0 for v in per_day_ag[day].values())
        items = sorted(per_day_ag[day].items(),
                       key=lambda kv: -(kv[1]["cost"] if _has_cost
                                        else (kv[1]["hit"] + kv[1]["miss"] + kv[1]["out"])))[:3]
        top3.append({"day": day, "items": [
            {"clone": k, "role": v["role"], **metrics(v)} for k, v in items]})
        for k, v in per_day_ag[day].items():
            m = metrics(v)
            if v["cost"] <= 0 and (v["hit"] + v["miss"]) < 5e6:
                continue
            if m["hit_ratio"] is not None and m["hit_ratio"] < 0.90 and v["miss"] > 1_000_000:
                waste.append({"day": day, "clone": k, "role": v["role"], "kind": "命中率低",
                              "evidence": "缓存命中 %.1f%%（未命中 %s tokens 按 %.2f 元/百万计价）"
                                          % (m["hit_ratio"] * 100, f'{v["miss"]:,}',
                                             prices["deepseek-official"]["miss"]),
                              "impact_cny": round(v["miss"] / 1e6 * prices["deepseek-official"]["miss"], 2),
                              "advice": "同一会话里重复贴长上下文；改为引用文件路径/分段读，提高缓存命中"})
            if m["in_per_call"] > 120000 and v["cost"] > 1:
                waste.append({"day": day, "clone": k, "role": v["role"], "kind": "单次上下文过大",
                              "evidence": "平均每请求输入 %s tokens（%d 次调用）" % (f'{m["in_per_call"]:,}', v["calls"]),
                              "impact_cny": round(v["cost"], 2),
                              "advice": "上下文已超 60K/请求，缓存命中价也线性涨；拆任务或换小上下文会话"})
            if m["out_ratio"] is not None and m["out_ratio"] < 0.001 and v["cost"] > 1:
                waste.append({"day": day, "clone": k, "role": v["role"], "kind": "投入产出比低",
                              "evidence": "输出/输入 %.3f%%，花费 ¥%.2f" % (m["out_ratio"] * 100, v["cost"]),
                              "impact_cny": round(v["cost"], 2),
                              "advice": "输入巨大产出极少：多为反复重读大文件/长日志；先检索再读"})

    # ── ② 本地 vs 官网 并列对账（provider 维度）───────────────
    waste.sort(key=lambda w: -w["impact_cny"])
    reconcile = []
    for day in sorted({d for d, _ in by_prov_day}):
        ours = {"hit": 0, "miss": 0, "out": 0, "cost": 0.0}
        for (d2, p2), v in by_dayp.items():
            if d2 == day:
                for f in ("hit", "miss", "out"):
                    ours[f] += v[f]
        ds = {f: 0 for f in ("hit", "miss", "out")}
        dsc = 0.0
        for (d2, p2), v in by_prov_day.items():
            if d2 == day and str(p2).startswith("deepseek"):
                dsc += v["cost"]
        for (d2, p2), v in by_dayp.items():
            if d2 == day and str(p2).startswith("deepseek"):
                for f in ("hit", "miss", "out"):
                    ds[f] += v[f]
        o = off.get(day) or {"hit": 0, "miss": 0, "out": 0, "cost": 0.0}
        o_in, c_in = o["hit"] + o["miss"], ds["hit"] + ds["miss"]
        reconcile.append({
            "day": day,
            "ours_in": c_in, "ours_out": ds["out"], "ours_cost": round(dsc, 2),
            "official_in": o_in, "official_out": o["out"], "official_cost": round(o["cost"], 2),
            "err_in_pct": round(abs(c_in - o_in) / max(1, o_in) * 100, 1) if o_in else None,
            "err_out_pct": round(abs(ds["out"] - o["out"]) / max(1, o["out"]) * 100, 1) if o["out"] else None,
            "err_cost_pct": round(abs(dsc - o["cost"]) / max(0.01, o["cost"]) * 100, 1) if o["cost"] else None,
            "official_scope": "官网=平台级账单，只对 deepseek-* 有对应；本地后端无账单",
        })

    ad_bill = {}
    ad_path = os.path.join(ROOT, "data/autodl/bill-daily.json")
    if os.path.exists(ad_path):
        try:
            ad_bill = (json.load(open(ad_path, encoding="utf-8")) or {}).get("days") or {}
        except Exception as e:
            ad_bill = {"_error": str(e)}
    ad_rows = []
    for day in sorted(set(list(ad_bill) + list(autodl_local))):
        if day.startswith("_"):
            continue
        b = ad_bill.get(day) or {}
        o = autodl_local.get(day) or {}
        ad_rows.append({"day": day, "official_total": b.get("total_yuan"),
                        "by_type": b.get("by_type") or {},
                        "ours_tokens": {"hit": o.get("hit", 0), "miss": o.get("miss", 0), "out": o.get("out", 0),
                                        "calls": o.get("calls", 0)}})
    # 统一对账所需的三组真值：官网（DeepSeek）、我方 DeepSeek 折算、AutoDL 账单
    off_by_day = off
    # 官网 blended 单价（¥/M tokens）；AutoDL 按总裁 2026-11-26 口径取它的一半
    _inp = lambda v: (v.get("hit") or 0) + (v.get("miss") or 0)
    _units = [(v.get("cost") or 0) / _inp(v) * 1e6 for v in off_by_day.values() if _inp(v)]
    _units = [u for u in _units if u > 0.05]
    fallback_unit = (sum(_units) / len(_units)) if _units else 0.0
    for _v in off_by_day.values():
        _v["unit_price"] = ((_v.get("cost") or 0) / _inp(_v) * 1e6) if _inp(_v) else 0.0
    def _unit(day):
        return (off_by_day.get(day) or {}).get("unit_price") or fallback_unit
    ds_day = {}
    for (d2, p2), v in by_dayp.items():
        if not str(p2).startswith("deepseek"):
            continue
        _ds = ds_day.setdefault(d2, {"hit": 0, "miss": 0, "out": 0, "cost": 0.0})
        for f in ("hit", "miss", "out"):
            _ds[f] += v[f]
    for (d2, p2), v in by_prov_day.items():
        if str(p2).startswith("deepseek"):
            ds_day.setdefault(d2, {"hit": 0, "miss": 0, "out": 0, "cost": 0.0})["cost"] += v["cost"]
    ours_by_day = {}
    for (d2, p2), v in by_dayp.items():
        _ob = ours_by_day.setdefault(d2, {"hit": 0, "miss": 0, "out": 0})
        for f in ("hit", "miss", "out"):
            _ob[f] += v[f]
    unified = []
    _d_from = locals().get("dfrom") or ""
    _d_to = locals().get("dto") or ""
    for day in sorted(set(list(off_by_day) + list(ours_by_day) + list(ad_bill))):
        if (_d_from and day < _d_from) or (_d_to and day > _d_to):
            continue                               # 区间外不入表（否则会把 10 月官网历史拉进来显示成"我们 0"）
        ds = ds_day.get(day) if isinstance(ds_day, dict) else None
        o = off_by_day.get(day) or {}
        off_in = (o.get("hit") or 0) + (o.get("miss") or 0)
        if off_in or (ds and (ds["hit"] + ds["miss"] + ds["out"])):
            our_in = (ds["hit"] + ds["miss"]) if ds else 0
            our_cost = ds["cost"] if ds else 0.0
            off_cost = o.get("cost") or 0.0
            e_in = round(abs(our_in - off_in) / off_in * 100, 1) if off_in and our_in else None
            e_cost = round(abs(our_cost - off_cost) / off_cost * 100, 1) if off_cost > 0 and our_cost else None
            _no_off = (day not in off_by_day)
            unified.append({"day": day, "source": "DeepSeek",
                            "ours_in": our_in, "off_in": (None if _no_off else off_in),
                            "err_in": (None if _no_off else e_in),
                            "ours_cost": round(our_cost, 2),
                            "off_cost": (None if _no_off else round(off_cost, 2)),
                            "err_cost": (None if _no_off else e_cost),
                            "note": ("官网当日尚未出账（DeepSeek 平台 T+1 结算）" if _no_off else
                                     ("我方偏低 %d tokens（疑似被删会话/未留痕调用）" % (off_in - our_in) if off_in > our_in * 1.15 else ""))})
        b = ad_bill.get(day) or {}
        adk = autodl_local.get(day) or {}          # 别用 a（会遮蔽 argparse 的 a）
        ours_ad_in = (adk.get("hit", 0) + adk.get("miss", 0))
        if b or ours_ad_in:
            unified.append({"day": day, "source": "AutoDL", "ours_in": ours_ad_in, "off_in": None,
                            "err_in": None,
                            "off_cost": (round(b["total_yuan"], 2) if b.get("total_yuan") is not None else None),
                            "err_cost": None, "by_type": b.get("by_type") or {},
                            "implied_per_m": (round(b["total_yuan"] / (ours_ad_in / 1e6), 4)
                                              if b.get("total_yuan") and ours_ad_in else None),
                            # 总裁 2026-11-26 口径：AutoDL 单价 = DeepSeek 官网单价的一半。
                            # 已用实账验证：11-25 折算 ¥127.17 vs mllm 实账 ¥119.52（误差 6.4%）。
                            "ours_cost": (round(ours_ad_in / 1e6 * _unit(day) * 0.5, 2)
                                          if ours_ad_in and _unit(day) else None),
                            "unit_half": (round(_unit(day) * 0.5, 4) if _unit(day) else None),
                            "err_cost": (round(abs(ours_ad_in / 1e6 * _unit(day) * 0.5 - (b.get("by_type") or {}).get("mllm_api", b.get("total_yuan")))
                                               / (b.get("by_type") or {}).get("mllm_api", b["total_yuan"]) * 100, 1)
                                         if ours_ad_in and _unit(day) and b.get("total_yuan") else None),
                            "non_token_yuan": round((b.get("total_yuan") or 0) - (b.get("by_type") or {}).get("mllm_api", b.get("total_yuan") or 0), 2),
                            "note": ("单价按总裁口径取当日官网半价 ¥%s/M ⇒ 折算 ¥%.2f；误差只比 mllm_api（账单另有实例/磁盘 ¥%.2f 非 token 费）"
                                             % ("%.4f" % (_unit(day) * 0.5), ours_ad_in / 1e6 * _unit(day) * 0.5,
                                                (b.get("total_yuan") or 0) - (b.get("by_type") or {}).get("mllm_api", b.get("total_yuan") or 0)))})
    totals = collections.defaultdict(lambda: {"off_cost": 0.0, "ours_cost": 0.0})
    for r in unified:
        t = totals[r["day"]]
        t["off_cost"] += r.get("off_cost") or 0.0
        t["ours_cost"] += r.get("ours_cost") or 0.0
        if r.get("off_cost") is not None:
            t["known"] = True
        if r["source"] == "AutoDL" and r.get("off_cost") and r.get("ours_cost") is None:
            t["ad_unpriced"] = True
        if r.get("ours_cost") is not None:
            t["ours_known"] = True
    for day, t in totals.items():
        unified.append({"day": day, "source": "合计", "ours_in": None, "off_in": None, "err_in": None,
                        "ours_cost": (round(t["ours_cost"], 2) if t.get("ours_known") else None),
                        "off_cost": (round(t["off_cost"], 2) if t.get("known") else None),
                        "err_cost": (round(abs(t["ours_cost"] - t["off_cost"]) / t["off_cost"] * 100, 1)
                                     if t.get("known") and t["off_cost"] > 0 and not t.get("ad_unpriced") else None),
                        "note": ("我方可折算的只有 DeepSeek；AutoDL 账单无 token 单价 ⇒ 合计误差不可比（列金额不列误差）"
                                 if t.get("ad_unpriced") else ("" if t.get("known") else "当日官网均未出账")),
                        "note": ("" if t.get("known") else "当日官网均未出账（DeepSeek T+1；AutoDL 凭证待恢复）")})
    unified.sort(key=lambda r: (r["day"], {"DeepSeek": 0, "AutoDL": 1, "合计": 2}[r["source"]]))
    summary = {
        "generated": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "range": [dfrom, dto], "rows": len(rows),
        "prices": {p_: {k: v for k, v in pr.items() if k in ("hit", "miss", "out")} for p_, pr in prices.items()},
        "price_fit": fit,
        "by_role": [{"clone": k[0], "role": k[1], "ag": v["ag"], **{kk: v[kk] for kk in ("hit", "miss", "out", "calls")},
                     "cost": round(v["cost"], 4)} for k, v in sorted(by_role.items(), key=lambda kv: -kv[1]["cost"])],
        "by_ag": [{"ag": k, **{kk: v[kk] for kk in ("hit", "miss", "out", "calls")}, "cost": round(v["cost"], 4)}
                  for k, v in sorted(by_ag.items(), key=lambda kv: -kv[1]["cost"])],
        "by_provider": [{"provider": k, **{kk: v[kk] for kk in ("hit", "miss", "out")}, "cost": round(v["cost"], 4)}
                        for k, v in sorted(by_prov.items(), key=lambda kv: -kv[1]["cost"])],
        "reconcile": reconcile,
        "top3": top3,
        "waste": waste[:12],
        "unified": unified,
        "autodl": {"ready": bool(ad_bill) and "_error" not in ad_bill,
                   "rows": ad_rows,
                   "note": "AutoDL 账单按 Asia/Shanghai 日、按实例/按小时计费，账单里没有 token 数 ⇒ 与我们 autodl-* 的 token 量只并列、不换算、不出误差率"},
        "md_source": "data/chenzhengqiu/outbox/autodl-billing-api-20261126.md（陈正秋取证）",
        "source": "会话日志 message.usage（hit=cacheReadTokens / miss=inputTokens / out=outputTokens）",
    }
    with open(os.path.join(ROOT, "reports/usage/per-ag-summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)

    if a.json:
        def conv(d):
            return {k: {kk: (round(vv, 4) if isinstance(vv, float) else vv) for kk, vv in v.items()}
                    for k, v in sorted(d.items(), key=lambda kv: -kv[1].get("cost", 0))}
        print(json.dumps({"rows": len(rows), "scanned_sessions": scanned, "range": [dfrom, dto],
                          "by_ag": conv(by_ag), "by_provider": conv(by_prov),
                          "prices": prices, "price_fit": fit}, ensure_ascii=False, indent=1))
        return 0

    print("  %s ~ %s｜扫描 %d 个会话｜%d 行 → %s" % (dfrom, dto, scanned, len(rows), OUT))
    print("  ── 按本地 AG 开销排序（cost 降序）──")
    for ag, v in sorted(by_ag.items(), key=lambda kv: -kv[1]["cost"])[:10]:
        print("   %-14s 命中 %8.2fM 未命中 %7.2fM 输出 %7.2fM  调用 %6d  ¥%8.2f"
              % (ag, v["hit"] / 1e6, v["miss"] / 1e6, v["out"] / 1e6, v["calls"], v["cost"]))
    print("  ── 按后端 ──")
    for prov, v in sorted(by_prov.items(),
                          key=lambda kv: -(kv[1]["hit"] + kv[1]["miss"] + kv[1]["out"]))[:8]:
        print("   %-18s 命中 %8.2fM 未命中 %7.2fM 输出 %7.2fM  ¥%8.2f"
              % (prov, v["hit"] / 1e6, v["miss"] / 1e6, v["out"] / 1e6, v["cost"]))
    print("  ── 三档单价（元/百万 token）── %s" % json.dumps(
        {p: {k: v for k, v in pr.items() if k in ("hit", "miss", "out")} for p, pr in prices.items()},
        ensure_ascii=False))
    print("     本地/订阅后端单价 = 0（不编现金成本）")
    print("  ── 与官网对账（dsh2 key，UTC 日）──")
    worst = 0.0
    for day in sorted({d for d, _ in by_dayp}):
        # DSH 的三个 deepseek-* provider 用的是同一把 key（DEEPSEEK_API_KEY，见 token-attrib 口径）
        ours = {"hit": 0, "miss": 0, "out": 0}
        for (_d, _p), _v in by_dayp.items():
            if _d == day and str(_p).startswith("deepseek"):
                for f in ("hit", "miss", "out"):
                    ours[f] += _v[f]
        o = off.get(day) or {"hit": 0, "miss": 0, "out": 0}
        o_in, c_in = o["hit"] + o["miss"], ours["hit"] + ours["miss"]
        if o_in == 0 and c_in == 0:
            continue
        err = abs(c_in - o_in) / max(1, o_in) * 100
        worst = max(worst, err)
        ours_cost = sum(v["cost"] for (d2, p2), v in by_prov_day.items() if d2 == day and str(p2).startswith("deepseek"))
        cerr = abs(ours_cost - o.get("cost", 0)) / max(0.01, o.get("cost", 0)) * 100
        print("   %s 输入 %8.2fM/官网 %8.2fM 误差 %5.1f%% %s｜金额 ¥%7.2f/¥%7.2f 误差 %5.1f%%"
              % (day, c_in / 1e6, o_in / 1e6, err, "⚠" if err > 10 else "✅",
                 ours_cost, o.get("cost", 0), cerr))
    print("  ── 按分身/职务（陈小九按 ROLE 分开）──")
    for k, v in sorted(by_role.items(), key=lambda kv: -kv[1]["cost"])[:8]:
        print("   %-14s %-8s 命中 %8.1fM 未命中 %6.1fM 输出 %6.2fM ¥%8.2f"
              % (k[0], k[1], v["hit"] / 1e6, v["miss"] / 1e6, v["out"] / 1e6, v["cost"]))
    print("  ── 每天本地 TOP3（按开销）──")
    for t in top3:
        line = "   %s " % t["day"]
        for i in t["items"]:
            line += "| %s(%s) ¥%.2f 命中%.0f%% " % (i["clone"], i["role"], i["cost"],
                                                    (i["hit_ratio"] or 0) * 100)
        print(line)
    print("  ── 瓶颈/浪费点（自动判据）──")
    for w in waste[:8]:
        print("   [%s] %s/%s %s：%s" % (w["kind"], w["day"], w["clone"], w["role"], w["evidence"]))
    # ★ 2026-11-29T16:0x：`worst` 是"最严重那条发现的等级" ⇒ >10 是**有发现（3）**，不是没跑成（1）。
    return 0 if worst <= 10 else 3


if __name__ == "__main__":
    sys.exit(main())
