#!/usr/bin/env python3
"""守则驳回台账：驳回谁负责返工、超期了没有。

背景（总裁 2026-11-22 14:22 提问）：「驳回的守则谁处理更新啊？」
—— 在此之前驳回只是把 status 改成 rejected，**没有 owner、没有期限、没有跟进**，
   条目躺在 registry 里，注入件里也已经把它剔掉（等于静默消失）。

本工具给出归属与账龄，默认只读：
  提案人（source=proposal:P-xxx → tools/rules-propose.py 的 --by）负责按批注重提；
  无提案人的（从 AGENTS.md / 注入件抽出来的）归守则维护者（默认 DP）。
  返工 = 新提案（旧条归档），不允许原地静默改文本后再上线。

用法：
  python3 tools/rules-reject-sweep.py                 # 看账：谁欠哪条、欠多久、批注原文
  python3 tools/rules-reject-sweep.py --json          # 机读
  python3 tools/rules-reject-sweep.py --stale-hours 24
  python3 tools/rules-reject-sweep.py --archive-stale 24 --apply
      # 超期未返工的驳回条目归档（留痕 reports/rules-retired.jsonl），需显式 --apply
"""
import argparse
import datetime
import json
import os

BASE = "/home/cx/dptest"
REG = f"{BASE}/rules/registry.json"
PROP = f"{BASE}/rules/proposals.jsonl"
RETIRED = f"{BASE}/reports/rules-retired.jsonl"
DEFAULT_OWNER = "陈小九-CTO（守则维护）"


def load_proposers():
    """proposal_id -> by（提案人）"""
    out = {}
    if not os.path.exists(PROP):
        return out
    for line in open(PROP, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        pid = rec.get("proposal_id")
        if pid:
            out[pid] = rec.get("by") or rec.get("owner") or ""
    return out


def parse_ts(v):
    if not v:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.datetime.strptime(v, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
            return dt
        except ValueError:
            continue
    return None


def age_hours(dt, now):
    if not dt:
        return None
    return round((now - dt).total_seconds() / 3600, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--stale-hours", type=float, default=24.0)
    ap.add_argument("--archive-stale", type=float, default=0.0,
                    help="超过这么多小时仍未返工 → 候选归档（配合 --apply）")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--reg", default=REG, help="registry 路径（自测用）")
    a = ap.parse_args()

    d = json.load(open(a.reg, encoding="utf-8"))
    proposers = load_proposers()
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))

    rows = []
    for r in d.get("rules", []):
        if r.get("status") not in ("rejected", "proposed_reject"):
            continue
        src = str(r.get("source") or "")
        pid = src.split("proposal:", 1)[1] if "proposal:" in src else ""
        owner = proposers.get(pid) or r.get("rework_owner") or DEFAULT_OWNER
        at = parse_ts(r.get("rejected_at") or r.get("decided_at") or r.get("approved_at"))
        rows.append({"id": r.get("id"), "kind": r.get("kind"), "scope": r.get("scope"),
                     "owner": owner, "proposal": pid, "批注": r.get("evidence") or "",
                     "rejected_at": at.isoformat(timespec="seconds") if at else "",
                     "岁数_小时": age_hours(at, now),
                     "text": " ".join(str(r.get("text") or "").split())[:90]})

    stale = [x for x in rows if (x["岁数_小时"] is None) or (x["岁数_小时"] >= a.stale_hours)]

    if a.json:
        print(json.dumps({"total": len(rows), "stale_hours": a.stale_hours,
                          "stale": [x["id"] for x in stale],
                          "rows": rows}, ensure_ascii=False, indent=1))
        return 0

    print(f"被驳回守则：{len(rows)} 条 ｜ 超 {a.stale_hours:g} 小时未返工：{len(stale)} 条")
    for x in rows:
        age = "—" if x["岁数_小时"] is None else f"{x['岁数_小时']:g}h"
        print(f"\n  {x['id']}  [{x['kind'] or '?'}·{x['scope']}]  账龄 {age}  欠账人 {x['owner']}")
        print(f"    批注：{x['批注'][:110]}")
        print(f"    现状：{x['text']}")
    if stale:
        print(f"\n超期未返工（≥{a.stale_hours:g}h）：{', '.join(x['id'] for x in stale)}")

    if a.apply and a.archive_stale:
        now_s = now.strftime("%Y-%m-%d %H:%M:%S")
        done = []
        for r in d.get("rules", []):
            if r.get("id") in {x["id"] for x in stale} and r.get("status") in ("rejected", "proposed_reject"):
                old = r.get("status")
                r["status"] = "archived"
                r["retired_reason"] = f"驳回后 {a.archive_stale:g} 小时无人返工，自动归档（rules-reject-sweep.py）"
                with open(RETIRED, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"id": r["id"], "from_status": old, "to_status": "archived",
                                        "reason": r["retired_reason"], "at": now_s,
                                        "by": "rules-reject-sweep"}, ensure_ascii=False) + "\n")
                done.append(r["id"])
        json.dump(d, open(a.reg, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"已归档：{done}")
    elif a.archive_stale:
        print("（演练：未加 --apply，未改动任何条目）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
