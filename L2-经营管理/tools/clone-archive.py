#!/usr/bin/env python3
# tools/clone-archive.py — 会话归档：区分「分身」与「临时会话」，产出归档计划
# 用法: python3 tools/clone-archive.py [--plan]   # 只生成清单/蒸馏摘要与归档计划
# 注意：真正的归档走 DSH 原生接口（plugins/clone-archive-tool.js → ctx.workspaceController
# .archiveSession），本脚本不搬会话目录——搬目录绕过 DSH 语义，会让索引列出打不开的会话。
import datetime, glob, json, os, subprocess, sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

SESS = "/home/cx/.dsh-02/sessions/--home-cx-dptest--"
ARCH = "/home/cx/dptest/reports/archive"
CLONES = "/home/cx/dptest/config/agnet/clones.json"

def distill(d):
    f = os.path.join(d, "session.v4.jsonl.zstd")
    raw = subprocess.run(["zstd", "-dc", f], capture_output=True).stdout.decode("utf-8", "replace")
    first_user = last_assistant = ""
    turns = 0
    for line in raw.split("\n"):
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("type") == "user/message" and not first_user:
            c = e.get("data", {}).get("content", [])
            first_user = (c[0].get("text", "") if c else "")[:300]
        if e.get("type") == "assistant/message":
            last_assistant = str(e.get("data", {}).get("content", ""))[:300]
        if e.get("type") == "turn/start":
            turns += 1
    return {"first_user": first_user, "last_assistant": last_assistant, "turns": turns,
            "raw_chars": len(raw), "tokens_est": len(raw) // 4}

def main():
    ap = _UP()
    ap.add_argument("--plan", action="store_true", help="产出归档计划（由 DSH 原生归档接口执行）")
    ap.add_argument("--older-than-days", type=int, default=1, help="只计划 N 天未活动的会话")
    args = ap.parse_args()
    clones = json.load(open(CLONES, encoding="utf-8"))["clones"]
    registered = {str(c.get("sid_current", "")).replace("session-", "") for c in clones if c.get("sid_current")}
    os.makedirs(ARCH, exist_ok=True)
    manifest = []
    plan = []
    titles = {}
    for f in glob.glob("/home/cx/.dsh-02/storages/session_projcache/sessions/*.json"):
        sid = os.path.basename(f).replace("session-", "").replace(".json", "")
        try:
            titles[sid] = json.load(open(f, encoding="utf-8"))["record"]["rows"].get("title", {}).get("val") or ""
        except Exception:
            pass
    for d in sorted(glob.glob(SESS + "/*")):
        sid = os.path.basename(d).replace("session-", "")
        if sid in registered:
            continue
        if not os.path.exists(os.path.join(d, "session.v4.jsonl.zstd")):
            continue
        info = distill(d)
        age = (datetime.datetime.now() - datetime.datetime.fromtimestamp(os.path.getmtime(d))).days
        kind = "named_clone" if titles.get(sid, "").startswith("陈小九") else (
               "subagent" if "You are teammate" in titles.get(sid, "") else "ephemeral")
        if kind == "named_clone":
            continue
        info.update({"sid": sid, "status": kind, "inactive_days": age,
                     "archived": False,
                     "mtime": datetime.datetime.fromtimestamp(os.path.getmtime(d)).isoformat()})
        json.dump(info, open(os.path.join(ARCH, sid + ".summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        manifest.append({"sid": sid, "tokens_est": info["tokens_est"], "turns": info["turns"],
                        "title": info["first_user"][:60], "status": kind, "inactive_days": age})
        if args.plan and age >= args.older_than_days:
            plan.append({"sid": sid, "kind": kind, "inactive_days": age})
    for d in sorted(glob.glob("/home/cx/.dsh-02/sessions-archive/*")):
        name = os.path.basename(d)
        if name == "legacy-v3":
            for l in sorted(glob.glob(d + "/*")):
                sz = sum(os.path.getsize(f) for f in glob.glob(l + "/*"))
                manifest.append({"sid": os.path.basename(l), "tokens_est": sz * 4, "turns": 0,
                                 "title": "legacy v3 残留（无 v4 会话，未被会话索引引用）", "status": "legacy_v3"})
            continue
        sp = os.path.join(d, "session.v4.jsonl.zstd")
        if os.path.exists(sp):
            raw = subprocess.run(["zstd", "-dc", sp], capture_output=True).stdout.decode("utf-8", "replace")
            manifest.append({"sid": name.replace("session-", ""), "tokens_est": len(raw) // 4,
                             "turns": raw.count('"type":"turn/start"'),
                             "title": "已归档会话（可恢复）", "status": "archived"})
    man = {"ts": datetime.datetime.now().astimezone().isoformat(), "archived_sessions": len(manifest),
           "total_tokens": sum(m["tokens_est"] for m in manifest), "plan": plan,
           "how": "DSH 原生接口：ctx.workspaceController.archiveSession({sessionId, stopActivity})（插件 clone-archive-tool）",
           "items": manifest}
    json.dump(man, open(os.path.join(ARCH, "manifest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(man, open("/home/cx/dptest/reviews-site/data/archive-manifest.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("归档清单:", len(manifest), "个未登记会话｜合计 tokens:", sum(m["tokens_est"] for m in manifest))
    for m in manifest[:8]:
        print("  ", m["sid"][:12], "≈", m["tokens_est"], "tok｜turns", m["turns"], "｜", m["title"])
    if plan:
        print("归档计划:", len(plan), "个会话｜执行方式：DSH 原生 archiveSession（插件 clone-archive-tool）")
    return 0

if __name__ == "__main__":
    sys.exit(main())
