#!/usr/bin/env python3
"""把 1 层流量按任务归属：每个 TSK 吃了几 turn / 几次 LLM 调用 / 多少 fresh·hit·out token，
以及该 turn 有没有产生业务进展（写动作）。

归属方式（可复算）：一个 turn 内 assistant 文本或 tool 调用参数里出现 TSK-xxxx，就把它记到该任务。
业务进展判据：本 turn 出现写动作（write/edit/patch 工具，或 bash 含 git commit / task-register /
stage-president-item / outbox 写入）。其余算"只读/聊天"。
用法：python3 tools/task-cost-attribution.py [--hours 24] [--json reports/task-cost.json]
"""
import argparse, json, os, re, subprocess, collections, datetime

TSK = re.compile(r"TSK-[A-Z0-9]+-\d+")
WRITE_HINTS = ("git commit", "task-register", "stage-president-item", "outbox/", "mem-write.py",
               "> /home/cx/dptest", ">> /home/cx/dptest", "apply.sh")
SESS = os.path.expanduser("~/.dsh-02/sessions")


def turns_of(path, cut):
    """流式产出一个 turn 的聚合。"""
    cur = None
    p = subprocess.Popen(["zstdcat", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    for raw in p.stdout:
        try:
            e = json.loads(raw)
        except Exception:
            continue
        t = int(e.get("time") or 0)
        if t < cut:
            continue
        ty = e.get("type"); d = e.get("data") or {}
        if ty == "turn/start":
            cur = dict(tasks=set(), calls=0, fresh=0, hit=0, out=0, tools=0, wrote=False, t0=t, t1=t)
        elif cur is None:
            continue
        elif ty == "assistant/message":
            cur["calls"] += 1
            u = d.get("usage") or {}
            cur["fresh"] += int(u.get("inputTokens") or 0)
            cur["hit"] += int(u.get("cacheReadTokens") or 0)
            cur["out"] += int(u.get("outputTokens") or 0)
            for c in (d.get("message") or {}).get("content") or []:
                if isinstance(c, dict):
                    for m in TSK.findall(c.get("text") or ""):
                        cur["tasks"].add(m)
        elif ty == "tool/call":
            cur["tools"] += 1
            a = str(d.get("arguments") or "")
            for m in TSK.findall(a):
                cur["tasks"].add(m)
            if (d.get("name") or "") in ("write", "edit", "patch", "file_write", "file_patch") or any(h in a for h in WRITE_HINTS):
                cur["wrote"] = True
        elif ty == "turn/end":
            cur["t1"] = t
            yield cur
            cur = None
    p.wait()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=24)
    ap.add_argument("--json", default="reports/task-cost.json")
    a = ap.parse_args()
    cut = int((datetime.datetime.now().timestamp() - a.hours * 3600) * 1000)
    per = collections.defaultdict(lambda: dict(turns=0, calls=0, fresh=0, hit=0, out=0, tools=0, wrote=0, dur=0.0, sessions=set()))
    tot = dict(turns=0, calls=0, fresh=0, hit=0, out=0, tools=0, wrote=0, unattributed_turns=0, unattributed_calls=0, idle_turns=0)
    for root, dirs, files in os.walk(SESS):
        if "session.v4.jsonl.zstd" not in files:
            continue
        sid = os.path.basename(root)
        for t in turns_of(os.path.join(root, "session.v4.jsonl.zstd"), cut):
            tot["turns"] += 1; tot["calls"] += t["calls"]; tot["fresh"] += t["fresh"]
            tot["hit"] += t["hit"]; tot["out"] += t["out"]; tot["tools"] += t["tools"]
            if t["wrote"]:
                tot["wrote"] += 1
            else:
                tot["idle_turns"] += 1
            if not t["tasks"]:
                tot["unattributed_turns"] += 1; tot["unattributed_calls"] += t["calls"]
                continue
            for task in t["tasks"]:
                r = per[task]
                r["turns"] += 1; r["calls"] += t["calls"]; r["fresh"] += t["fresh"]
                r["hit"] += t["hit"]; r["out"] += t["out"]; r["tools"] += t["tools"]
                r["wrote"] += 1 if t["wrote"] else 0
                r["dur"] += max(t["t1"] - t["t0"], 0) / 1000.0
                r["sessions"].add(sid)
    # 回合 registry 看状态与年龄
    reg = {}
    try:
        for l in open("data/task-registry.jsonl", encoding="utf-8"):
            try:
                d = json.loads(l)
            except Exception:
                continue
            tid = d.get("id") or d.get("task_id")
            if tid:
                reg[tid] = d
    except FileNotFoundError:
        pass
    rows = []
    for tid, r in per.items():
        g = reg.get(tid) or {}
        rows.append(dict(task=tid, status=g.get("status") or g.get("state") or "?", category=g.get("category") or "?",
                         title=str(g.get("title") or "")[:60],
                         turns=r["turns"], calls=r["calls"], fresh=r["fresh"], hit=r["hit"], out=r["out"],
                         tools=r["tools"], wrote_turns=r["wrote"], dur_s=round(r["dur"], 1),
                         sessions=len(r["sessions"])))
    rows.sort(key=lambda x: -x["calls"])
    out = {"generated": datetime.datetime.now().isoformat(timespec="seconds"), "window_hours": a.hours,
           "total": tot, "tasks": rows}
    os.makedirs("reports", exist_ok=True)
    json.dump(out, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("总 turn %d ｜ 有写动作 %d（%.1f%%）｜ 只读/聊天 %d（%.1f%%）｜ 无任务归属 turn %d（%.1f%%）调用 %d"
          % (tot["turns"], tot["wrote"], 100 * tot["wrote"] / max(tot["turns"], 1), tot["idle_turns"],
             100 * tot["idle_turns"] / max(tot["turns"], 1), tot["unattributed_turns"],
             100 * tot["unattributed_turns"] / max(tot["turns"], 1), tot["unattributed_calls"]))
    print("%-22s %-10s %4s %5s %9s %9s %8s %5s %6s" % ("task", "status", "trn", "call", "fresh", "hit", "out", "wr", "dur_s"))
    for r in rows[:25]:
        print("%-22s %-10s %4d %5d %9d %9d %8d %5d %6.0f" % (r["task"], r["status"][:10], r["turns"], r["calls"],
                                                            r["fresh"], r["hit"], r["out"], r["wrote_turns"], r["dur_s"]))


if __name__ == "__main__":
    main()
