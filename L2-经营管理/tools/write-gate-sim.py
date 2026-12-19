#!/usr/bin/env python3
"""写入质量门仿真：按时间顺序回放历史条目，模拟"如果当时有写入门，会拦下什么"

规则（三档，可分别开关统计）：
  R1 碎片：纯列表项/命令/代码块/表格行
  R2 过短：< 15 字（不含标点）
  R3 近重复：与已保留条目同 scope 且 embedding 余弦 ≥ 阈值（默认 0.95）
只读，不修改任何数据。
"""
from __future__ import annotations
import argparse, json, re, urllib.request

API = "http://127.0.0.1:8766"
H = {"x-ag-id": "gate-sim"}
FRAG = re.compile(r"^(\s*[-*]\s|\s*\d+[\.、]\s|```|\|)|^\s*(node|python3|curl|git|systemctl)\b")
# 关键标识符（任务号/席位 id/编号）：这些不同 ⇒ 即使文本极像也**不能**判重
IDENT = re.compile(r"[A-Z]{2,}-[A-Z0-9]+-\d+|chen[a-z]{3,}|R-\d{3}|TSK-[A-Z]+-\d+|\b\d{3,}\b")


def ids_of(t: str) -> frozenset:
    return frozenset(IDENT.findall(t))


def fetch(uid):
    req = urllib.request.Request(f"{API}/list?user_id={uid}&limit=800&all_states=1", headers=H)
    return json.loads(urllib.request.urlopen(req, timeout=90).read()).get("items") or []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cos", type=float, default=0.95)
    ap.add_argument("--min-chars", type=int, default=15)
    a = ap.parse_args()

    from fastembed import TextEmbedding
    import numpy as np
    model = TextEmbedding(model_name="BAAI/bge-small-zh-v1.5")

    rows = []
    for uid in ("vcompany", "seat:chenxiaojiu", "chenxiaojiu-dp", "chenzhenggong", "chenxiaojiu-qw2"):
        try:
            rows += [(uid, x) for x in fetch(uid)]
        except Exception:
            pass
    live = [(uid, x) for uid, x in rows
            if (x.get("metadata") or {}).get("state") not in ("tombstone", "rejected")]
    live.sort(key=lambda t: str(t[1].get("created_at") or ""))
    print(f"回放条目 {len(live)}（按 created_at 排序）")

    kept, kept_vec, stats = [], [], {"dup": 0, "frag": 0, "short": 0, "kept": 0}
    dup_samples = []
    for uid, it in live:
        text = re.sub(r"\s+", " ", str(it.get("memory") or "")).strip()
        if not text:
            continue
        if FRAG.search(text):
            stats["frag"] += 1
            continue
        if len(text) < a.min_chars:
            stats["short"] += 1
            continue
        vec = np.asarray(list(model.embed([text]))[0], dtype=np.float32)
        vec /= (np.linalg.norm(vec) + 1e-9)
        cur_ids = ids_of(text)
        dup_of = None
        for k_uid, k_text, k_vec, k_ids in kept_vec:
            if k_uid != uid:
                continue
            # 标识符不同 ⇒ 是不同事实，绝不合并（防"陈正与≈陈正一"这类误合）
            if cur_ids != k_ids:
                continue
            if float(np.dot(vec, k_vec)) >= a.cos:
                dup_of = k_text
                break
        if dup_of is not None:
            stats["dup"] += 1
            if len(dup_samples) < 8:
                dup_samples.append((text[:50], dup_of[:50]))
            continue
        kept_vec.append((uid, text, vec, cur_ids))
        kept.append(text)
        stats["kept"] += 1

    n = len(live)
    print(f"\n结果：保留 {stats['kept']}｜近重复拦下 {stats['dup']}｜碎片 {stats['frag']}｜过短 {stats['short']}")
    print(f"拦截率 {100*(n-stats['kept'])/max(n,1):.1f}%  →  库从 {n} 条降到 {stats['kept']} 条")
    print("\n近重复样例（新 vs 已有）：")
    for x, y in dup_samples:
        print(f"  - {x}\n    ≈ {y}")


if __name__ == "__main__":
    main()
