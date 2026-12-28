#!/usr/bin/env python3
"""Summarize latest QWFN1010 turns after the 17:43 collapse."""
import json
import subprocess
from collections import Counter
from datetime import datetime, timezone, timedelta

ZSTD = "/home/cx/.dsh-02/sessions/--home-cx-dptest--/session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6/session.v4.jsonl.zstd"
CACHE = "/home/cx/.dsh-02/storages/session_projcache/sessions/session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6.json"
NEEDLES = (
    "编制错位",
    "create_goal",
    "reply-im",
    "agent_preset",
    "vcompany-chenfangzhu",
    "goal-0a2e0aab",
    "8 行",
    "desktop-chenxiaojiu",
)

proc = subprocess.run(
    ["zstd", "-dc", ZSTD],
    stdout=subprocess.PIPE,
    stderr=subprocess.DEVNULL,
    check=True,
)
lines = proc.stdout.splitlines()
print(f"lines={len(lines)} bytes={len(proc.stdout)}")

events = []
for raw in lines:
    try:
        ev = json.loads(raw)
    except Exception:
        continue
    events.append(ev)

print(f"events={len(events)} last_seq={events[-1].get('seq')} last_type={events[-1].get('type')}")
last_time = events[-1].get("time")
if isinstance(last_time, (int, float)):
    # DSH times in this repo have been ~1.79e12 ms
    ts = last_time / 1000 if last_time > 1e12 else last_time
    if ts > 1e12:
        ts = last_time / 1000
    # heuristic: if still huge, treat as ms since a custom epoch? previous probes used raw 1792488...
    try:
        dt = datetime.fromtimestamp(last_time / 1000, tz=timezone(timedelta(hours=8)))
        print(f"last_time_raw={last_time} as_ms={dt.isoformat()}")
    except Exception as e:
        print(f"last_time_raw={last_time} parse_err={e}")


def turn_of(ev):
    data = ev.get("data") or {}
    if isinstance(data, dict) and "turn" in data:
        return data.get("turn")
    return None


# last 30 unique turns
turn_ids = []
for ev in events:
    t = turn_of(ev)
    if t is not None and (not turn_ids or turn_ids[-1] != t):
        turn_ids.append(t)
print("last_20_turns", turn_ids[-20:])

# summarize last 12 turns
want = set(turn_ids[-12:])
by_turn = {}
for ev in events:
    t = turn_of(ev)
    if t not in want:
        continue
    rec = by_turn.setdefault(
        t,
        {
            "types": Counter(),
            "tools": Counter(),
            "tool_args": [],
            "user": [],
            "assistant": [],
            "errors": [],
            "start": None,
            "end": None,
            "end_reason": None,
        },
    )
    typ = ev.get("type")
    rec["types"][typ] += 1
    data = ev.get("data") or {}
    if typ == "turn/start":
        rec["start"] = ev.get("time")
    if typ == "turn/end":
        rec["end"] = ev.get("time")
        rec["end_reason"] = (data.get("reason") or {}).get("kind") if isinstance(data.get("reason"), dict) else data.get("reason")
    if typ == "tool/call":
        name = data.get("name")
        rec["tools"][name] += 1
        args = data.get("arguments")
        rec["tool_args"].append((name, str(args)[:180]))
    if typ == "tool/result":
        msg = data.get("message") or {}
        content = msg.get("content") if isinstance(msg, dict) else None
        text = ""
        if isinstance(content, list):
            text = "".join(c.get("text", "") for c in content if isinstance(c, dict))
        elif isinstance(content, str):
            text = content
        if text.startswith("Error") or "must be" in text[:80]:
            rec["errors"].append(text[:160])
    if typ == "user/message":
        content = data.get("content") or []
        if isinstance(content, list):
            text = "".join(c.get("text", "") for c in content if isinstance(c, dict))
        else:
            text = str(content)
        rec["user"].append(text[:240])
    if typ == "assistant/message":
        msg = data.get("message") or {}
        content = msg.get("content") if isinstance(msg, dict) else []
        texts = []
        if isinstance(content, list):
            for c in content:
                if isinstance(c, dict) and c.get("type") in ("text", "reasoning"):
                    texts.append((c.get("type"), (c.get("text") or "")[:200]))
        rec["assistant"].extend(texts)

print("\n==== last turns ====")
for t in turn_ids[-12:]:
    rec = by_turn[t]
    print(f"\n-- turn {t} start={rec['start']} end={rec['end']} reason={rec['end_reason']} --")
    print("types", dict(rec["types"]))
    print("tools", dict(rec["tools"]))
    if rec["errors"]:
        print("errors", rec["errors"][:4])
    for u in rec["user"][:2]:
        print("USER", u.replace("\n", " | ")[:240])
    for kind, txt in rec["assistant"][-3:]:
        print(f"ASST[{kind}]", txt.replace("\n", " | ")[:240])
    for name, args in rec["tool_args"][:6]:
        print("CALL", name, args.replace("\n", " ")[:200])

print("\n==== needle hits in last 400 events ====")
for ev in events[-400:]:
    raw = json.dumps(ev, ensure_ascii=False)
    hits = [n for n in NEEDLES if n in raw]
    if hits:
        typ = ev.get("type")
        t = turn_of(ev)
        print(ev.get("seq"), typ, "turn", t, hits, raw[:220].replace("\n", " "))

print("\n==== projection ====")
try:
    cache = json.loads(open(CACHE, encoding="utf-8").read())
    rows = cache["record"]["rows"]
    title = (rows.get("title") or {}).get("val")
    goal = (rows.get("goal") or {}).get("val")
    print("title", title)
    print("goal_snip", json.dumps(goal, ensure_ascii=False)[:500])
except Exception as e:
    print("cache err", e)
