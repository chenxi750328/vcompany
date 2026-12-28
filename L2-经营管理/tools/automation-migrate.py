#!/usr/bin/env python3
# tools/automation-migrate.py — 自动化任务归属复算与迁移
# 原则：自动化归属三层——系统层(systemd timer，会话无关，最稳) / 分身层(clone_id L4 定义) / 会话层(DSH schedule，绑 sid，会话崩溃或迁移即失效)
# 用法: python3 tools/automation-migrate.py [--plan]
import glob, json, os, subprocess, sys, datetime

SCHED = "/home/cx/.dsh-02/storages/schedule.json"
CLONES = "/home/cx/dptest/config/agnet/clones.json"
LEDGER = "/home/cx/dptest/reports/automation-ledger.jsonl"

def systemd_timers():
    out = subprocess.run(["systemctl", "--user", "list-timers", "--all"], capture_output=True, text=True).stdout
    import re
    units = []
    for line in out.split("\n")[1:]:
        toks = line.split()
        timers = [t for t in toks if t.endswith(".timer")]
        if timers:
            i = toks.index(timers[0])
            units.append({"timer": timers[0], "activates": toks[i + 1] if i + 1 < len(toks) else ""})
    return units

def main():
    d = json.load(open(SCHED, encoding="utf-8"))
    tasks = d.get("tables", {}).get("tasks", {})
    clones = json.load(open(CLONES, encoding="utf-8"))["clones"]
    sid2clone = {str(c.get("sid_current", "")).replace("session-", ""): c["clone_id"] for c in clones if c.get("sid_current")}
    timers = systemd_timers()
    rows = []
    for tid, v in tasks.items():
        sid = str(v.get("sessionId", "")).replace("session-", "")
        clone = sid2clone.get(sid)
        rows.append({"task_id": tid, "session_id": v.get("sessionId"), "clone": clone or "野会话（未登记分身）",
                     "kind": v["record"].get("kind"), "title": v["record"].get("title"),
                     "risk": "会话层自动化：sid 变化即失效" if not clone else "绑定有效"})
    out = {"ts": datetime.datetime.now().astimezone().isoformat(),
           "session_bound_tasks": len(rows),
           "system_timers": len(timers),
           "tasks": rows,
           "recommendation": "需要 agent 判断的自动化 → 挂 clone_id（分身层）并由 systemd 触发探针；纯机械探针 → systemd timer；会话层 schedule 只用于临时任务，迁移时必须重建"}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0

if __name__ == "__main__":
    sys.exit(main())
