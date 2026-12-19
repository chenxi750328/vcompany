#!/usr/bin/env python3
"""拉 DeepSeek 官方用量导出（usage/export zip）→ 按 key/模型/天聚合 + 官方计价

产物 reports/deepseek-official.json：
{
  generated_at, month, prices:{model:{type:price}},
  keys:{ "<api_key_name>": { total:{hit,miss,out,req,cost},
                             models:{model:{hit,miss,out,cost}},
                             days:{ "YYYY-MM-DD": {hit,miss,out,cost, models:{...}} } } }
}
认证：~/.dsh-02/.deepseek-user-token（600），只读调用，token 不入日志。
"""
import collections
import csv
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile

TOKFILE = os.path.expanduser("~/.dsh-02/.deepseek-user-token")
OUT = "/home/cx/dptest/reports/deepseek-official.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

TYPES = {"input_cache_hit_tokens": "hit", "input_cache_miss_tokens": "miss",
         "output_tokens": "out"}


def headers():
    tok = open(TOKFILE, encoding="utf-8").read().strip()
    return {"Authorization": f"Bearer {tok}", "User-Agent": UA, "Accept": "*/*",
            "Origin": "https://platform.deepseek.com",
            "Referer": "https://platform.deepseek.com/usage"}


def fetch_month(year, month):
    url = f"https://platform.deepseek.com/api/v0/usage/export?year={year}&month={month}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers()), timeout=120) as r:
        return zipfile.ZipFile(io.BytesIO(r.read()))


def parse(zf):
    rows = []
    for n in zf.namelist():
        if n.startswith("amount") and n.endswith(".csv"):
            rows += list(csv.DictReader(io.StringIO(zf.read(n).decode("utf-8-sig", "replace"))))
    return rows


def main():
    now = time.localtime()
    months = []
    # 本月 + 上月（跨月时窗口才完整）
    months.append((now.tm_year, now.tm_mon))
    pm, py = (now.tm_mon - 1, now.tm_year) if now.tm_mon > 1 else (12, now.tm_year - 1)
    months.append((py, pm))

    keys = collections.defaultdict(lambda: {"total": collections.Counter(),
                                            "models": collections.defaultdict(collections.Counter),
                                            "days": collections.defaultdict(lambda: collections.defaultdict(collections.Counter))})
    prices = collections.defaultdict(dict)
    fetched = []
    for y, m in months:
        try:
            zf = fetch_month(y, m)
        except Exception as e:
            print(f"  {y}-{m:02d} 拉取失败: {type(e).__name__} {str(e)[:80]}")
            continue
        rows = parse(zf)
        fetched.append(f"{y}-{m:02d}({len(rows)}行)")
        for r in rows:
            t = r.get("type") or ""
            short = TYPES.get(t)
            if not short:
                continue
            try:
                amt = int(float(r.get("amount") or 0))
                price = float(r.get("price") or 0)
            except ValueError:
                continue
            key = r.get("api_key_name") or "(未知)"
            model = r.get("model") or "?"
            day = r.get("utc_date") or "?"
            cost = amt * price
            prices[model][short] = price
            k = keys[key]
            k["total"][short] += amt
            k["total"]["cost"] += cost
            k["models"][model][short] += amt
            k["models"][model]["cost"] += cost
            k["days"][day][model][short] += amt
            k["days"][day][model]["cost"] += cost

    def plain(c):
        return {k: (round(v, 6) if isinstance(v, float) else v) for k, v in c.items()}

    data = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "fetched": fetched,
            "prices": {m: dict(v) for m, v in prices.items()},
            "keys": {}}
    for key, k in keys.items():
        days = {}
        for day, models in k["days"].items():
            agg = collections.Counter()
            for mm, c in models.items():
                agg.update(c)
            days[day] = {"hit": agg["hit"], "miss": agg["miss"], "out": agg["out"],
                         "cost": round(agg["cost"], 6),
                         "models": {mm: plain(c) for mm, c in models.items()}}
        data["keys"][key] = {
            "total": {kk: (round(vv, 6) if isinstance(vv, float) else vv) for kk, vv in k["total"].items()},
            "models": {mm: plain(c) for mm, c in k["models"].items()},
            "days": days,
        }

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(data, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print(f"已生成 {OUT}")
    print(f"  月份: {', '.join(fetched)}")
    print("  单价（CNY/token）:")
    for m, p in prices.items():
        print(f"    {m}: hit={p.get('hit')} miss={p.get('miss')} out={p.get('out')}")
    print("  各 key 本月合计（近两月合并）:")
    for key, k in sorted(data["keys"].items(), key=lambda kv: -kv[1]["total"].get("cost", 0))[:6]:
        t = k["total"]
        print(f"    {key[:28]:<30} hit {t.get('hit',0):>13,}  miss {t.get('miss',0):>11,}"
              f"  out {t.get('out',0):>10,}  ¥{t.get('cost',0):>8.2f}")


if __name__ == "__main__":
    main()
