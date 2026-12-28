#!/usr/bin/env python3
# tools/whoami.py — 分身身份复算：DSH 会话记录不含身份字段，身份由 AGNET + clones.json 显式绑定
# 用法: python3 tools/whoami.py            # 当前会话（读 DSH_SESSION_ID）
#       python3 tools/whoami.py --session <id>
#       python3 tools/whoami.py --json
import argparse, json, os, sys, yaml

BASE = "/home/cx/dptest"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default=os.environ.get("DSH_SESSION_ID", ""))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true", help="返回 rc=1 若身份未登记或与 AGNET 漂移")
    ap.add_argument("--register", metavar="CLONE_ID", help="把当前 sid 登记到 clones.json 的该分身")
    args = ap.parse_args()

    agnet = yaml.safe_load(open(os.path.join(BASE, "config/agnet/chenxiaojiu.agnet.yaml"), encoding="utf-8"))
    clones = json.load(open(os.path.join(BASE, "config/agnet/clones.json"), encoding="utf-8"))

    sid = args.session
    if args.register:
        import datetime
        for c in clones["clones"]:
            if c["clone_id"] == args.register:
                old = c.get("sid_current")
                if old != sid:
                    c["sid_history"] = c.get("sid_history", []) + [{"sid": sid, "since": datetime.datetime.now().astimezone().isoformat(), "note": "会话重建/恢复后重新绑定"}]
                c["sid_current"] = sid
                json.dump(clones, open(os.path.join(BASE, "config/agnet/clones.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
                print("登记：", args.register, "sid_current =", sid, "（历史", len(c["sid_history"]), "条）")
                return 0
        print("未知分身:", args.register, file=sys.stderr)
        return 1
    clone = next((c for c in clones["clones"] if c.get("sid_current") == sid or c.get("session_id") == sid), None)
    identity = agnet["L2_role"]["identity"]

    out = {
        "session_id": sid,
        "profile": os.environ.get("DSH_PROFILE", ""),
        "ag_id": identity["ag_id"],
        "name": identity["name"],
        "org_seat": identity["org_seat"],
        "feishu_identity": identity["feishu_identity"],
        "clone": clone["clone_id"] if clone else "未登记（默认主 AG 本体）",
        "clone_role": clone["role"] if clone else "未知",
        "backend_policy": clone["backend_policy"] if clone else "未绑定",
        "scope": clone["scope"] if clone else [],
        "ledger_actor": clone["ledger_actor"] if clone else identity["ag_id"],
        "can_self_verdict": clone.get("can_self_verdict", False) if clone else False,
        "identity_source": "config/agnet/chenxiaojiu.agnet.yaml + config/agnet/clones.json",
        "l4_tasks": clone.get("l4_tasks", []) if clone else [],
        "memory_injection_budget": clone.get("memory_injection_budget", {}) if clone else {},
        "sid_current": clone.get("sid_current") if clone else None,
        "sid_history": clone.get("sid_history", []) if clone else [],
        "scope": clone.get("scope", []) if clone else [],
        "drift": [] if clone else ["会话未登记在 clones.json：身份只能靠 persona 文本，不可复算"],
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("我是 " + out["name"] + "（" + out["ag_id"] + "）｜席位：" + out["org_seat"] + "｜飞书：" + out["feishu_identity"])
        print("分身：" + out["clone"] + "（" + out["clone_role"] + "）｜后端策略：" + out["backend_policy"] + "｜台账 actor：" + out["ledger_actor"])
        if out["l4_tasks"]:
            print("职责（L4 任务定义）：")
            for t in out["l4_tasks"]:
                print("  " + t["id"] + " | " + str(t.get("trigger", "")) + " | 验收: " + str(t.get("acceptance", "")))
            b = out["memory_injection_budget"]
            print("注入预算: " + str(b.get("inject_tokens_max", "?")) + " tokens（后端 " + str(b.get("backend")) + " 窗口 " + str(b.get("backend_context_tokens")) + " × " + str(b.get("inject_ratio")) + "）｜scope: " + ", ".join(out["scope"]))
        for d in out["drift"]:
            print("漂移:", d)
    return 1 if (args.check and out["drift"]) else 0

if __name__ == "__main__":
    sys.exit(main())
