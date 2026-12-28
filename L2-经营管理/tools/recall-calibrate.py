#!/usr/bin/env python3
"""召回阈值标定（不拍数字，用数据定）

思路：
  正样本：从记忆库里取 N 条条目，用"它自己的原文"当查询 → 应当被召回到自己
  负样本：M 条与库无关的域外问句 → 理想情况不应召回任何东西
  指标：在各阈值下算 precision / recall / 误报率(FP)，选满足 FP≤5% 且 recall 最高的阈值
  产出：config/recall-calibration.json（含样本量、模型、库规模、日期）+ 守卫字段
运行：python3 tools/recall-calibrate.py [--pos 40] [--neg 20]
"""
from __future__ import annotations
import json, os, random, re, urllib.request, datetime

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

API = os.environ.get("MEM0_API", "http://127.0.0.1:8766")
OUT = "/home/cx/dptest/config/recall-calibration.json"
H = {"content-type": "application/json", "x-ag-id": "calibrate"}

NEG_QUERIES = [
    "红烧肉怎么做好吃", "明天上海天气如何", "python 装饰器怎么写", "量子纠缠的实验验证",
    "怎么练引体向上", "推荐一部科幻电影", "如何种植多肉植物", "股票市盈率怎么算",
    "英语雅思怎么准备", "飞机为什么会飞", "咖啡因对身体的影响", "如何更换汽车轮胎",
    "什么是区块链共识算法", "怎么给猫剪指甲", "钢琴入门练习曲推荐", "如何写一首五言绝句",
    "洗衣机不排水怎么修", "太阳系有几颗行星", "如何腌笃鲜", "马拉松训练计划",
]


def post(path, body=None, timeout=90):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(API + path, data=data,
                                 headers={"content-type": "application/json", "x-ag-id": "calibrate"})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def norm(s):
    return re.sub(r"\s+", "", str(s))[:40]


def main():
    ap = _UP()
    ap.add_argument("--pos", type=int, default=40)
    ap.add_argument("--neg", type=int, default=20)
    a = ap.parse_args()

    allm = post("/list?user_id=vcompany&limit=600")
    items = [x for x in (allm.get("items") or [])
             if len(str(x.get("memory") or "")) >= 25
             and (x.get("metadata") or {}).get("state") not in ("tombstone", "rejected")]
    random.seed(7)
    sample = random.sample(items, min(a.pos, len(items)))
    print(f"库内可用条目 {len(items)}，抽正样本 {len(sample)}")

    pos_scores, self_hit = [], 0
    for it in sample:
        q = str(it.get("memory"))[:120]
        r = post("/search", {"query": q, "scope": "all", "limit": 5})
        hits = r.get("results") or []
        found = [h for h in hits if norm(h.get("memory")) == norm(it.get("memory"))]
        if found:
            self_hit += 1
            pos_scores.append(float(found[0].get("score") or 0))
        elif hits:
            pos_scores.append(float(hits[0].get("score") or 0))
    print(f"正样本召回自身: {self_hit}/{len(sample)}；正样本得分中位数 {sorted(pos_scores)[len(pos_scores)//2]:.3f}")

    negs = NEG_QUERIES[: a.neg]
    neg_scores = []
    for q in negs:
        r = post("/search", {"query": q, "scope": "all", "limit": 3})
        hits = r.get("results") or []
        if hits:
            neg_scores.append(float(hits[0].get("score") or 0))
        else:
            neg_scores.append(0.0)
    neg_scores.sort()
    p95 = neg_scores[int(len(neg_scores) * 0.95) - 1] if len(neg_scores) >= 2 else max(neg_scores or [0])
    print(f"负样本 top1 分数：p50={neg_scores[len(neg_scores)//2]:.3f} p95={p95:.3f} max={max(neg_scores):.3f}")

    rows = []
    best = None
    for thr in [round(0.40 + 0.02 * i, 2) for i in range(0, 26)]:
        tp = sum(1 for s in pos_scores if s >= thr)
        fp = sum(1 for s in neg_scores if s >= thr)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / len(pos_scores) if pos_scores else 0.0
        fpr = fp / len(neg_scores) if neg_scores else 0.0
        rows.append({"thr": thr, "tp": tp, "fp": fp, "precision": round(prec, 3),
                     "recall": round(rec, 3), "fpr": round(fpr, 3)})
        if fpr <= 0.05 and (best is None or rec > best["recall"]):
            best = rows[-1]
    print(f"\n{'阈值':>5}{'TP':>4}{'FP':>4}{'精度':>7}{'召回':>7}{'误报率':>8}")
    for r in rows[::2]:
        mark = "  ← 选中" if best and r["thr"] == best["thr"] else ""
        print(f"{r['thr']:>5}{r['tp']:>4}{r['fp']:>4}{r['precision']:>7.2f}{r['recall']:>7.2f}{r['fpr']:>8.2f}{mark}")
    if not best:
        best = max(rows, key=lambda r: (r["recall"] - 2 * r["fpr"]))
        print(f"[warn] 无阈值满足 FP≤5%，退化为最大化 recall-2*fpr：{best['thr']}")

    corpus_points = post("/stats").get("points", 0)
    calib = {
        "recall_min_score": best["thr"],
        "recall_top_k": 3,
        "recall_min_query_chars": 10,
        "calibrated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "valid_days": 7,
        "corpus_points": corpus_points,
        "samples": {"positives": len(pos_scores), "negatives": len(neg_scores), "self_recall": self_hit},
        "metrics": best,
        "curve": rows,
        "embedder": "BAAI/bge-small-zh-v1.5",
        "reranker": "BAAI/bge-reranker-base",
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(calib, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n标定结果：阈值 {best['thr']}｜精度 {best['precision']}｜召回 {best['recall']}｜误报 {best['fpr']}")
    print(f"已写入 {OUT}（有效期 {calib['valid_days']} 天；库规模 {corpus_points}，变化超过 20% 需重标）")


if __name__ == "__main__":
    main()
