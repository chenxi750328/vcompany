#!/usr/bin/env python3
# 从 ollama journal 提取 27B 逐任务真实缓存命中率（服务端 ground truth）
# 原理: new prompt(task.n_tokens=N) + restored checkpoint(n_past=M) => hit=M/N
import subprocess, re, sys, json, datetime

since = sys.argv[1] if len(sys.argv) > 1 else "24 hours ago"
raw = subprocess.run(["journalctl", "--no-pager", "-u", "ollama", "--since", since],
                     capture_output=True, text=True).stdout
tasks = {}   # id -> dict
order = []
cur = None
for line in raw.splitlines():
    m = re.search(r"^\w+ \d+ \d+:\d+:\d+ +\S+ +ollama\[\d+\]: slot +operator\(\): id +\d+ \| task (\d+) \| new prompt, n_ctx_slot = (\d+), n_keep = \d+, task\.n_tokens = (\d+)", line)
    if m:
        cur = {"id": m.group(1), "nctx": int(m.group(2)), "ntok": int(m.group(3)),
               "n_past": 0, "pev_ms": None, "pev_tok": None, "gen": None, "tg": None,
               "ts": line.split(" ", 4)[4].strip()[:12], "restored": False}
        tasks[cur["id"]] = cur; order.append(cur["id"]); continue
    if cur is None: continue
    m = re.search(r"task (\d+) \| restored context checkpoint.*?n_past = (\d+)", line)
    if m and m.group(1) == cur["id"]:
        cur["n_past"] = int(m.group(2)); cur["restored"] = True
    m = re.search(r"prompt eval time = +(\d+(?:\.\d+)?) ms / +(\d+) tokens", line)
    if m: cur["pev_ms"], cur["pev_tok"] = int(float(m.group(1))), int(m.group(2))
    m = re.search(r"eval time = +(\d+)\.\d+ ms / +(\d+) tokens.*?(\d+\.\d+) tokens per second", line)
    if m: cur["gen"], cur["tg"] = int(m.group(2)), float(m.group(3))

rows = [tasks[i] for i in order if tasks[i].get("pev_tok")]
out = []
for t in rows:
    hit = t["n_past"] / t["ntok"] if t["ntok"] else 0.0
    out.append({**t, "hit": round(hit, 4), "wall_s": (t["pev_ms"]//1000) + (t["gen"]//max(t["tg"],1) if t["gen"] else 0)})
avg = sum(o["hit"] for o in out)/len(out) if out else 0
print(json.dumps({"n_tasks": len(out), "avg_hit": round(avg,4),
                  "full_miss": sum(1 for o in out if o["hit"]==0),
                  "rows": out[-60:]}, ensure_ascii=False, indent=1))
