#!/usr/bin/env python3
"""历史重复清洗（B）：同桶 + 标识符相同 + 余弦≥阈值 → 保留最早一条，其余标 tombstone。

用法：
  python3 tools/mem-dedupe.py            # 只看报告（dry-run）
  python3 tools/mem-dedupe.py --apply    # 真执行（软删，可追回）
"""
from __future__ import annotations
import argparse, json, re, urllib.request, datetime, os

API = "http://127.0.0.1:8766"
H = {"content-type": "application/json", "x-ag-id": "dedupe"}
IDENT = re.compile(r"[A-Z]{2,}-[A-Z0-9]+-\d+|chen[a-z]{3,}|R-\d{3}|\b\d{3,}\b")
REPORT = "/home/cx/dptest/reports/mem-dedupe.jsonl"


def get(path):
    return json.loads(urllib.request.urlopen(urllib.request.Request(API + path, headers=H), timeout=120).read())


def post(path, body):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(), headers=H)
    return json.loads(urllib.request.urlopen(req, timeout=120).read())


def norm(t):
    return re.sub(r"\s+", " ", str(t or "")).strip()


def ids_of(t):
    return frozenset(IDENT.findall(t))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cos", type=float, default=0.95)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    from fastembed import TextEmbedding
    import numpy as np
    model = TextEmbedding(model_name="BAAI/bge-small-zh-v1.5")

    buckets = ["vcompany", "seat:chenxiaojiu", "chenxiaojiu", "chenxiaojiu-dp", "chenxiaojiu-qw2",
               "chenzhenggong", "seat:chenzhenggong"]
    plan = []
    for uid in buckets:
        try:
            items = [x for x in (get(f"/list?user_id={uid}&limit=900&all_states=1").get("items") or [])
                     if (x.get("metadata") or {}).get("state") not in ("tombstone", "rejected")]
        except Exception:
            continue
        items.sort(key=lambda x: str(x.get("created_at") or ""))
        kept = []   # (id, text, vec, ids)
        for it in items:
            text = norm(it.get("memory"))
            if len(text) < 8:
                continue
            cur_ids = ids_of(text)
            vec = np.asarray(list(model.embed([text]))[0], dtype=np.float32)
            vec /= (np.linalg.norm(vec) + 1e-9)
            dup = None
            for kid, ktext, kvec, kvec_ids in kept:
                if kvec_ids != cur_ids:
                    continue
                if float(np.dot(vec, kvec)) >= a.cos:
                    dup = kid
                    break
            if dup:
                plan.append({"uid": uid, "drop": it.get("id"), "keep": dup, "text": text[:80]})
            else:
                kept.append((it.get("id"), text, vec, cur_ids))

    print(f"计划合并 {len(plan)} 条（保留最早一条，其余标 tombstone）")
    from collections import Counter
    print("按桶:", dict(Counter(p["uid"] for p in plan)))
    for p in plan[:5]:
        print(f"  drop {p['drop'][:8]} → keep {p['keep'][:8]}｜{p['text'][:60]}")
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    with open(REPORT, "w", encoding="utf-8") as f:
        for p in plan:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    if not a.apply:
        print(f"\n[dry-run] 未修改任何数据；报告 {REPORT}\n加 --apply 执行")
        return
    ok = 0
    for p in plan:
        r = post("/tombstone", {"id": p["drop"], "reason": f"重复于 {p['keep']}（mem-dedupe）"})
        if r.get("ok"):
            ok += 1
    print(f"\n已标记失效 {ok}/{len(plan)} 条（软删，可按 id 追回）")


if __name__ == "__main__":
    main()
