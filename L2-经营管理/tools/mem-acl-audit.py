#!/usr/bin/env python3
"""tools/mem-acl-audit.py — 记忆可见范围审计（只观测，不修改任何数据）

总裁 2026-11-03：「先不要乱提升，先监控一段时间用离线纠正的方式」

本脚本只读：从 mem0 拉全量条目，按当前存储推断"有效可见范围"，输出报告供人工/VP 决策。
不做任何写入、不自动提升。
"""
from __future__ import annotations

import json
import os
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

API = os.environ.get("MEM0_API", "http://127.0.0.1:8766")
OUT = "/home/cx/dptest/reports/mem-acl-audit.json"
TZ = timezone(timedelta(hours=8))

# floor 建议表（只用于观测）—— 按内容特征判定，不依赖 tag 命名
FLOOR_RULES = [
    ("company", ("总裁", "裁定", "规则", "禁止", "以后必须", "统一口径", "红线")),
    ("seat",    ("进度", "已完成", "下一步", "待办", "pending", "教训", "卡点")),
]
RANK = {"self": 0, "seat": 1, "company": 2}


def hint_for(text: str, tags: list[str]) -> str | None:
    blob = (text or "") + " " + " ".join(tags)
    best = None
    for level, kws in FLOOR_RULES:
        if any(k in blob for k in kws):
            if best is None or RANK[level] > RANK[best]:
                best = level
    return best


def fetch_all(uid: str) -> list[dict]:
    url = f"{API}/list?user_id={uid}&limit=5000"
    req = urllib.request.Request(url, headers={"x-ag-id": "acl-audit"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode()).get("items") or []


def effective_scope(user_id: str) -> tuple[str, str, str]:
    """从现有存储推断 (visibility, ag_id, clone_id)。存量无 acl 时的过渡逻辑。"""
    if user_id == "vcompany":
        return "company", "", ""
    if user_id.startswith("seat:"):
        return "seat", user_id.split(":", 1)[1], ""
    if user_id.startswith("self:"):
        parts = user_id.split(":")
        return "self", (parts[1] if len(parts) > 1 else ""), (parts[2] if len(parts) > 2 else "")
    if "-" in user_id:                      # chenxiaojiu-dp
        ag, clone = user_id.split("-", 1)
        return "self", ag, clone
    return "self", user_id, ""


def main() -> None:
    items: list[dict] = []
    for uid in ("vcompany", "seat:chenxiaojiu", "chenxiaojiu", "chenxiaojiu-dp", "chenxiaojiu-qw2"):
        try:
            items += fetch_all(uid)
        except Exception as e:
            print(f"[warn] {uid}: {str(e)[:60]}")
    seen, rows = set(), []
    for it in items:
        if it.get("id") in seen:
            continue
        seen.add(it.get("id"))
        md = it.get("metadata") or {}
        uid = it.get("user_id") or "vcompany"
        vis, ag, clone = effective_scope(uid)
        tags = [str(t).lower() for t in (md.get("tags") or [])]
        hint = hint_for(str(it.get("memory") or ""), tags)
        rows.append({
            "id": it.get("id"), "user_id": uid, "visibility": vis, "ag_id": ag, "clone_id": clone,
            "tags": tags, "created_at": it.get("created_at"),
            "floor_hint": hint,
            "would_raise": bool(hint and RANK[hint] > RANK[vis]),
            "text": str(it.get("memory") or "")[:120],
        })

    by_vis = Counter(r["visibility"] for r in rows)
    by_owner = defaultdict(Counter)
    for r in rows:
        by_owner[r["ag_id"] or "company"][r["visibility"]] += 1
    suggest = [r for r in rows if r["would_raise"]]
    def older_than_24h(ts: str) -> bool:
        if not ts:
            return False
        try:
            t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            return t < datetime.now(timezone.utc) - timedelta(hours=24)
        except Exception:
            return False

    old_self = [r for r in rows if r["visibility"] == "self" and older_than_24h(r["created_at"])]

    report = {
        "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "total": len(rows),
        "by_visibility": dict(by_vis),
        "by_owner": {k: dict(v) for k, v in sorted(by_owner.items())},
        "suggest_raise_count": len(suggest),
        "suggest_raise_by_category": dict(Counter(r["floor_hint"] for r in suggest)),
        "self_older_than_24h": len(old_self),
        "samples_suggest_raise": [{k: r[k] for k in ("id", "visibility", "floor_hint", "tags", "text")}
                                  for r in suggest[:10]],
        "samples_old_self": [{k: r[k] for k in ("id", "created_at", "text")} for r in old_self[:5]],
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    print(f"总条目 {report['total']}")
    print(f"可见范围分布 {report['by_visibility']}")
    print(f"建议提升（仅观测，未修改）: {report['suggest_raise_count']} 条 —— 按类别 {report['suggest_raise_by_category']}")
    print(f"self 且超过 24h: {report['self_older_than_24h']} 条")
    print(f"报告: {OUT}")


if __name__ == "__main__":
    main()
