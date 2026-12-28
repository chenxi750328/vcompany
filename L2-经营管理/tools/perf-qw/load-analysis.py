import json, subprocess, glob, datetime, os
from collections import defaultdict

base = "/home/cx/.dsh-02/sessions"
rows = []
for f in glob.glob(base + "/**/session.v4.jsonl.zstd", recursive=True):
    try:
        out = subprocess.run(["zstd", "-dc", f], capture_output=True, timeout=25).stdout
    except Exception:
        continue
    preset = None
    provider = None
    model = None
    n = 0
    tin = 0
    tout = 0
    last = None
    for line in out.splitlines():
        try:
            r = json.loads(line)
        except Exception:
            continue
        t = r.get("type")
        d = r.get("data", {})
        if t == "agent-preset/selected":
            preset = d.get("preset", {}).get("id") or d.get("id") or preset
        elif t == "request/header":
            c = d.get("header", {}).get("config", {})
            provider = c.get("provider") or provider
            model = c.get("model") or model
        elif t == "assistant/message":
            u = d.get("usage") or d
            if u.get("inputTokens") is not None:
                n += 1
                tin += u.get("inputTokens", 0)
                tout += u.get("outputTokens", 0)
                last = r.get("time")
    if n:
        rows.append(dict(sid=os.path.basename(os.path.dirname(f)), preset=preset,
                        provider=provider, model=model, reqs=n, tin=tin, tout=tout, last=last))

bp = defaultdict(lambda: dict(reqs=0, tin=0, tout=0, sess=0))
bpr = defaultdict(lambda: dict(reqs=0, tin=0, tout=0))
for r in rows:
    p = r["preset"] or "(none)"
    bp[p]["reqs"] += r["reqs"]
    bp[p]["tin"] += r["tin"]
    bp[p]["tout"] += r["tout"]
    bp[p]["sess"] += 1
    q = r["provider"] or "?"
    bpr[q]["reqs"] += r["reqs"]
    bpr[q]["tin"] += r["tin"]
    bpr[q]["tout"] += r["tout"]

print("=== 按 AG preset（全部历史会话） ===")
for p, v in sorted(bp.items(), key=lambda x: -x[1]["reqs"])[:22]:
    print("  {:34} sess={:>3} reqs={:>5} in={:>9} out={:>7}".format(p, v["sess"], v["reqs"], v["tin"], v["tout"]))

print("=== 按 provider ===")
for p, v in sorted(bpr.items(), key=lambda x: -x[1]["reqs"]):
    print("  {:18} reqs={:>5} in={:>10} out={:>8}".format(p, v["reqs"], v["tin"], v["tout"]))

cut = datetime.datetime(2026, 10, 4, 12, 0).timestamp() * 1000
print("=== 12:00 后活跃会话 ===")
for r in sorted([r for r in rows if r["last"] and r["last"] > cut], key=lambda x: -x["last"]):
    ts = datetime.datetime.fromtimestamp(r["last"] / 1000).strftime("%H:%M")
    print("  {:28} preset={:20} prov={:8} reqs={:>4} in={:>8} out={:>6} last={}".format(
        r["sid"][:28], str(r["preset"])[:20], str(r["provider"]), r["reqs"], r["tin"], r["tout"], ts))
