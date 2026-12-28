#!/usr/bin/env python3
"""tools/memory-health.py — 记忆层每日巡检，写出四个非空字段。

四字段（TSK-DEL-20261162）：
  namespace_counts          各 user_id 的条目数
  provenance_coverage       带来源（metadata.source 或 path）的比例，0~1
  empty_recall_rate_24h     近 24 小时召回埋点里 empty=true 的比例，0~1
  unindexed_active_sessions 24 小时内有活动、且不在 turn 索引游标里的会话 id

产物：reports/memory-health-<YYYY-MM-DD>.json
mem0 不可达时计数字段写 0 / {}，不写 null，退出码仍为 0（文件本身要合法）。
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone

BASE = "/home/cx/dptest"
MEM0 = os.environ.get("MEM0_URL") or "http://127.0.0.1:8766"
STATS = os.path.join(BASE, "reports/mem0-recall-stats.jsonl")
CURSOR = os.path.join(BASE, "reports/mem0-index-cursor.json")
RUNTIME = os.path.join(BASE, "reviews-site/data/resourceboard-runtime.json")
ROSTER = os.path.join(BASE, "config/dispatch/roster.json")
TZ8 = timezone(timedelta(hours=8))
ACTIVE_MIN = 24 * 60


def now_local():
    return datetime.now(TZ8)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def http_json(url, timeout=60):
    req = urllib.request.Request(url, headers={"x-ag-id": "chenxiaojiu"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def list_items(user_id=None, limit=4000):
    q = {"all_states": "1", "limit": str(limit)}
    if user_id:
        q["user_id"] = user_id
    url = MEM0.rstrip("/") + "/list?" + urllib.parse.urlencode(q)
    try:
        data = http_json(url, timeout=90)
    except Exception:
        return None
    items = data.get("items") if isinstance(data, dict) else None
    return items if isinstance(items, list) else []


def namespace_and_provenance():
    """先一次拉全表；拉不到再按编制表的共享库和 seat 层逐个点名。"""
    items = list_items(None, 8000)
    if items:
        counts = Counter(str(x.get("user_id") or "(none)") for x in items)
        return dict(counts), _coverage(items), True
    roster = load_json(ROSTER, {})
    uids = ["vcompany"]
    for ag in roster.get("ags") or []:
        raw = str(ag.get("id") or "").strip()
        if not raw:
            continue
        uids.append("seat:" + raw.split("-")[0])
    seen = []
    counts = {}
    pooled = []
    ok = False
    for uid in dict.fromkeys(uids):
        batch = list_items(uid, 6000)
        if batch is None:
            counts[uid] = 0
            continue
        ok = True
        counts[uid] = len(batch)
        pooled.extend(batch)
        seen.append(uid)
    return counts, (_coverage(pooled) if pooled else 0.0), ok


def _coverage(items):
    if not items:
        return 0.0
    hit = 0
    for x in items:
        md = x.get("metadata") or {}
        if md.get("source") or md.get("path"):
            hit += 1
    return round(hit / len(items), 4)


def empty_recall_24h():
    cutoff = time.time() - 24 * 3600
    tot = emp = 0
    if not os.path.exists(STATS):
        return 0.0, 0
    with open(STATS, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            ts = d.get("ts")
            epoch = _parse_ts(ts)
            if epoch is None or epoch < cutoff:
                continue
            tot += 1
            if d.get("empty"):
                emp += 1
    if not tot:
        return 0.0, 0
    return round(emp / tot, 4), tot


def _parse_ts(ts):
    if isinstance(ts, (int, float)):
        return float(ts) / 1000.0 if ts > 10_000_000_000 else float(ts)
    if not isinstance(ts, str) or not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def indexed_sids():
    sids = set()
    if not os.path.exists(CURSOR):
        return sids
    with open(CURSOR, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            sid = o.get("sid") or o.get("session_id")
            if sid:
                sids.add(str(sid))
    return sids


def unindexed_active(indexed):
    runtime = load_json(RUNTIME, {})
    seats = runtime.get("seats") or {}
    out = []
    if isinstance(seats, dict):
        rows = seats.values()
    elif isinstance(seats, list):
        rows = seats
    else:
        rows = []
    for seat in rows:
        if not isinstance(seat, dict):
            continue
        sid = seat.get("session_id") or ""
        if not sid:
            continue
        mins = seat.get("last_activity_min")
        recent = isinstance(mins, (int, float)) and mins <= ACTIVE_MIN
        if not (seat.get("running") or recent):
            continue
        if sid not in indexed:
            out.append(sid)
    return out


def main():
    counts, coverage, mem0_ok = namespace_and_provenance()
    rate, samples = empty_recall_24h()
    indexed = indexed_sids()
    missing = unindexed_active(indexed)
    today = now_local().strftime("%Y-%m-%d")
    doc = {
        "ts": now_local().isoformat(),
        "task_id": "TSK-DEL-20261162",
        "mem0_ok": mem0_ok,
        "namespace_counts": counts,
        "namespace_count_cap": 6000,
        "provenance_coverage": coverage,
        "empty_recall_rate_24h": rate,
        "empty_recall_samples_24h": samples,
        "unindexed_active_sessions": missing,
        "active_window_min": ACTIVE_MIN,
        "indexed_sessions": len(indexed),
    }
    for key in (
        "namespace_counts",
        "provenance_coverage",
        "empty_recall_rate_24h",
        "unindexed_active_sessions",
    ):
        if doc[key] is None:
            raise SystemExit("字段 %s 为 null" % key)
    out = os.path.join(BASE, "reports", "memory-health-%s.json" % today)
    tmp = out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, out)
    print(json.dumps(doc, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
