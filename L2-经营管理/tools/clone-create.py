#!/usr/bin/env python3
# tools/clone-create.py — 规范化创建分身（避免"野分身"）
# 用法: python3 tools/clone-create.py --clone-id DP --type persistent --role "DSH 基础设施健康" \
#        --scope infra,dsh,systemd --wo WO-123 [--sid session-xxxx] [--render-persona]
import argparse, datetime, json, os, subprocess, sys

CLONES = "/home/cx/dptest/config/agnet/clones.json"
LEDGER = "/home/cx/dptest/reports/clone-ledger.jsonl"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clone-id", required=True)
    ap.add_argument("--type", choices=["persistent", "ephemeral"], required=True)
    ap.add_argument("--role", required=True)
    ap.add_argument("--scope", default="cog")
    ap.add_argument("--wo", default=None, help="任务闭环型必须挂 WO")
    ap.add_argument("--sid", default=None)
    ap.add_argument("--render-persona", action="store_true")
    args = ap.parse_args()

    d = json.load(open(CLONES, encoding="utf-8"))
    if any(c["clone_id"] == args.clone_id for c in d["clones"]):
        print("分身已存在:", args.clone_id, file=sys.stderr)
        return 1
    if args.type == "ephemeral" and not args.wo:
        print("闭环型分身必须挂 WO（§15 归因）", file=sys.stderr)
        return 1
    entry = {
        "clone_id": args.clone_id,
        "sid_current": args.sid,
        "sid_history": [{"sid": args.sid, "since": datetime.datetime.now().astimezone().isoformat(), "note": "创建"}] if args.sid else [],
        "type": args.type,
        "role": args.role,
        "seat": "chenxiaojiu",
        "instance_of": "chenxiaojiu",
        "scope": [s.strip() for s in args.scope.split(",")],
        "backend_policy": "auto（按任务 tier × 成本）",
        "cost_budget": {"cash_cny_per_day": 0, "subscription_quota": "cursor"},
        "memory_injection_policy": {"base": ["身份", "现行口径", "L4"], "base_tokens_est": 400,
            "task_package": "tools/cog-query.py --task <desc>", "ceiling_tokens": 4000,
            "escalation": "超上限拆子任务 fan-out"},
        "l4_tasks": [],
        "lifecycle": {"created_by_wo": args.wo, "retire_on": "任务闭环" if args.type == "ephemeral" else "编制撤销"}
    }
    d["clones"].append(entry)
    json.dump(d, open(CLONES, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": datetime.datetime.now().astimezone().isoformat(), "event": "clone_created", "clone": entry}, ensure_ascii=False) + "\n")
    print("创建分身:", args.clone_id, "（", args.type, "）｜scope:", entry["scope"], "｜WO:", args.wo)
    if args.render_persona:
        subprocess.run(["python3", "/home/cx/dptest/tools/agnet-render-persona.py", "--apply", "--clone", args.clone_id])
    return 0

if __name__ == "__main__":
    sys.exit(main())
