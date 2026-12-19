#!/usr/bin/env python3
"""mem-backfill-provenance.py — 给存量 mem0 条目补 metadata.source / metadata.path

infra-health 可溯源率只认 metadata.source 或 metadata.path。
historic docs/recent 写入只把路径放在 tags 或正文前缀 【doc·path】，导致 0.6%。

策略（只补，不改正文）：
  1) 正文匹配 ^【(doc|report|recent)·([^】]+)】 → source=<kind>, path=<cap>
  2) 否则 tags 里出现 docs/|reports/|data/ 路径 → source=tag-path, path=<tag>
  3) 已有 source 或 path 的跳过

用法：
  python3 tools/mem-backfill-provenance.py --dry-run
  python3 tools/mem-backfill-provenance.py --limit 500
  python3 tools/mem-backfill-provenance.py          # 全量
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.request

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

API = "http://127.0.0.1:8766"
CALLER = "chenxiaojiu"
PREFIX = re.compile(r"^【(doc|report|recent)·([^】]+)】")
PATHISH = re.compile(r"^(docs|reports|data)/")


def req(method, path, payload=None, timeout=60):
    data = None if payload is None else json.dumps(payload).encode()
    r = urllib.request.Request(
        API + path,
        data=data,
        method=method,
        headers={"content-type": "application/json", "x-ag-id": CALLER},
    )
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def list_all(uid="vcompany", limit=6000):
    """一次拉全量。必须带 all_states=1（与 infra-health 同口径）。
    mem0 /list 不支持可靠 offset；分页会重复返回同一批。"""
    r = req("GET", f"/list?user_id={uid}&all_states=1&limit={limit}")
    return r.get("items") or r.get("results") or []


def infer(item):
    md = item.get("metadata") or {}
    if md.get("source") or md.get("path"):
        return None
    text = item.get("memory") or item.get("text") or ""
    m = PREFIX.match(text)
    if m:
        kind, path = m.group(1), m.group(2).strip()
        source = {"doc": "docs", "report": "reports", "recent": "recent"}.get(kind, kind)
        return {"source": source, "path": path, "provenance_backfilled": True}
    for t in (md.get("tags") or []):
        t = str(t)
        if PATHISH.match(t):
            source = t.split("/", 1)[0]
            return {"source": source, "path": t, "provenance_backfilled": True}
    return None


def main():
    ap = _UP()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--user-id", default="vcompany")
    a = ap.parse_args()

    items = list_all(a.user_id)
    print(f"loaded {len(items)} from {a.user_id}")
    would = updated = skipped = failed = 0
    t0 = time.time()
    for x in items:
        patch = infer(x)
        if not patch:
            skipped += 1
            continue
        would += 1
        if a.dry_run:
            if would <= 5:
                print(f"  [would] {x.get('id')} → {patch}")
            if a.limit and would >= a.limit:
                break
            continue
        try:
            req("POST", "/mem/update", {"id": x["id"], "metadata": patch}, timeout=30)
            updated += 1
        except Exception as e:
            failed += 1
            if failed <= 5:
                print(f"  [fail] {x.get('id')}: {e}")
        if a.limit and updated >= a.limit:
            break
        if updated and updated % 200 == 0:
            print(f"  … updated {updated}/{would} ({time.time()-t0:.0f}s)")

    print(json.dumps({
        "user_id": a.user_id,
        "total": len(items),
        "candidates": would,
        "updated": updated,
        "skipped": skipped,
        "failed": failed,
        "dry": a.dry_run,
        "seconds": round(time.time() - t0, 1),
    }, ensure_ascii=False, indent=2))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
