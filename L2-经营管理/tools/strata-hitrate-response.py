#!/usr/bin/env python3
"""P1 的剂量-反应曲线：命中率 → decode（在固定上下文桶/生成长度桶内比较，降低混杂）。

数据源：tools/strata-request-dataset.py 产出的 requests.jsonl
用法：python3 tools/strata-hitrate-response.py [--jsonl PATH]
"""
from __future__ import annotations
import argparse, json, pathlib

def med(v):
    v = sorted(v); return v[len(v)//2] if v else None

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jsonl", default="/mnt/h/runbook/strata-ab/requests.jsonl")
    a = ap.parse_args()
    recs = [json.loads(l) for l in pathlib.Path(a.jsonl).read_text(encoding="utf-8").splitlines() if l.strip()]
    recs = [r for r in recs if "hit_pct" in r and "decode_tps" in r and r.get("ctx_tokens")]
    print(f"=== 命中率剂量-反应（n={len(recs)}）===")

    def curve(rows, label):
        bins = [(0,70),(70,80),(80,85),(85,90),(90,93),(93,96),(96,101)]
        print(f"\n  ── {label} ──")
        print(f"    {'命中率区间':<12}{'n':>5}{'decode中位':>11}{'上下文中位':>11}{'生成长度中位':>13}")
        prev = None
        for lo, hi in bins:
            g = [r for r in rows if lo <= r["hit_pct"] < hi]
            if len(g) < 8: continue
            d = med([r["decode_tps"] for r in g])
            ctx = med([r["ctx_tokens"] for r in g]); gl = med([r["gen_tokens"] for r in g])
            print(f"    [{lo:>3},{hi:>3})   {len(g):>5}{d:>11.1f}{ctx:>11}{gl:>13}")
            prev = d
        return

    curve(recs, "全部请求（未控制混杂）")
    # 控制：中等上下文 + 中等生成长度
    mid = [r for r in recs if 65536 <= r["ctx_tokens"] < 131072 and 200 <= r.get("gen_tokens", 0) <= 2000]
    curve(mid, "控制后：上下文 64–128K 且生成长度 200–2000")
    mid2 = [r for r in recs if 131072 <= r["ctx_tokens"] < 196608 and 200 <= r.get("gen_tokens", 0) <= 2000]
    curve(mid2, "控制后：上下文 128–192K 且生成长度 200–2000")

    # 关键外推：把命中率从当前中位数提升到 +6pp，decode 提升多少
    for label, rows in (("64–128K 桶", mid), ("128–192K 桶", mid2)):
        if len(rows) < 40: continue
        r0 = [r for r in rows if abs(r["hit_pct"] - med([x["hit_pct"] for x in rows])) <= 1.5]
        r1 = [r for r in rows if r["hit_pct"] >= med([x["hit_pct"] for x in rows]) + 6]
        if r0 and r1:
            d0, d1 = med([r["decode_tps"] for r in r0]), med([r["decode_tps"] for r in r1])
            print(f"\n  ⇒ {label}：命中率 {med([x['hit_pct'] for x in rows]):.1f}%（n={len(r0)}）decode {d0:.1f}"
                  f" → 命中率 +6pp（n={len(r1)}）decode {d1:.1f}  ⇒ **+{d1-d0:.1f} tok/s（{100*(d1-d0)/d0:+.1f}%）**")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
