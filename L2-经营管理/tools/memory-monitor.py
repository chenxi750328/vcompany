#!/usr/bin/env python3
"""tools/memory-monitor.py — 记忆库自动监控（不改任何东西，只观测 + 落快照 + 告警）

监控项：
  · 总量 / 按标签分布（auto 正则抽取、semantic 语义抽取、task/ruling/claim…）
  · 最近写入（1h / 24h）
  · 语义抽取是否在跑（semantic 条数变化）
  · 离线抽取游标（reports/memory-extract-state.json）
  · mem0-api 健康
输出：reports/memory-monitor.json + 一行摘要；异常时退出码 1 并打印 ⚠
"""
import json, os, subprocess, sys, time, collections

BASE = "/home/cx/dptest"
API = "http://127.0.0.1:8766"
OUT = f"{BASE}/reports/memory-monitor.json"
CURSOR = f"{BASE}/reports/memory-extract-state.json"
AUDIT = os.path.expanduser("~/.mem0/api-audit.log")


def get(url):
    try:
        out = subprocess.run(["curl", "-s", "-m", "20", url], capture_output=True, text=True, timeout=25).stdout
        return json.loads(out)
    except Exception:
        return {}


def main():
    now = time.time()
    stats = get(f"{API}/stats")
    lst = get(f"{API}/list?user_id=vcompany&limit=2000").get("items") or []
    tags = collections.Counter()
    recent_1h = recent_24h = 0
    for i in lst:
        md = i.get("metadata") or {}
        for t in (md.get("tags") or []):
            tags[str(t).lower()] += 1
        ts = i.get("updated_at") or i.get("created_at") or ""
        # mem0 时间可能是 ISO 或 epoch
        try:
            t = time.mktime(time.strptime(str(ts)[:19], "%Y-%m-%dT%H:%M:%S")) if "T" in str(ts) else float(ts)
        except Exception:
            t = 0
        if t and now - t <= 3600:
            recent_1h += 1
        if t and now - t <= 86400:
            recent_24h += 1
    cursor = {}
    try:
        cursor = json.load(open(CURSOR, encoding="utf-8")).get("cursors", {})
    except Exception:
        pass
    ok = bool(stats.get("points")) and get(f"{API}/health").get("ok")
    snapshot = {
        "ts": time.strftime("%F %T"),
        "ok": ok,
        "points": stats.get("points"),
        "recent_1h": recent_1h,
        "recent_24h": recent_24h,
        "tag_top": tags.most_common(10),
        "semantic": tags.get("semantic", 0),
        "auto": tags.get("auto", 0),
        "extract_cursor": cursor,
    }
    json.dump(snapshot, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"[memory] points={snapshot['points']} 1h+{recent_1h} 24h+{recent_24h} "
          f"auto={snapshot['auto']} semantic={snapshot['semantic']} cursor={cursor} ok={ok}")
    if not ok:
        print("⚠ mem0-api 不可用")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
