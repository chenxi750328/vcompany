#!/usr/bin/env python3
# tools/clone-probe.py — 分身探针：登记状态、上下文水位、蒸馏率、野分身检测
# 用法: python3 tools/clone-probe.py [--json]
import glob, json, os, subprocess, sys, datetime

SESS = "/home/cx/.dsh-02/sessions/--home-cx-dptest--"
CLONES = "/home/cx/dptest/config/agnet/clones.json"
MEMORY = "/home/cx/dptest/memory/MEMORY.md"
CLAIMS = "/home/cx/dptest/reports/claims.jsonl"

def session_stats(d):
    f = os.path.join(d, "session.v4.jsonl.zstd")
    if not os.path.exists(f):
        return None
    raw = subprocess.run(["zstd", "-dc", f], capture_output=True).stdout
    per = {}
    n = 0
    for line in raw.decode("utf-8", "replace").split("\n"):
        if not line.strip():
            continue
        n += 1
        try:
            t = json.loads(line).get("type", "?")
        except Exception:
            t = "?"
        per[t] = per.get(t, 0) + len(line)
    return {"sid": os.path.basename(d).replace("session-", ""),
            "compressed": os.path.getsize(f),
            "raw_chars": sum(per.values()),
            "tokens_est": sum(per.values()) // 4,
            "events": n,
            "assistant_share": round(per.get("assistant/message", 0) / max(1, sum(per.values())) * 100, 1),
            "compactions": per.get("compaction/summary", 0),
            "mtime": datetime.datetime.fromtimestamp(os.path.getmtime(f)).isoformat()}

def main():
    import _cli
    _cli.parse_args(prog="tools/clone-probe.py",
                    description="分身探针：会话登记 × 记忆蒸馏率扫描（写 reports/clone-probe.json）")
    clones = json.load(open(CLONES, encoding="utf-8"))["clones"]
    registered = {str(c.get("sid_current","")).replace("session-","") for c in clones if c.get("sid_current")}
    mem = os.path.getsize(MEMORY)
    claims = os.path.getsize(CLAIMS) if os.path.exists(CLAIMS) else 0
    titles = {}
    for f in glob.glob("/home/cx/.dsh-02/storages/session_projcache/sessions/*.json"):
        sid = os.path.basename(f).replace("session-", "").replace(".json", "")
        try:
            titles[sid] = json.load(open(f, encoding="utf-8"))["record"]["rows"].get("title", {}).get("val", "")
        except Exception:
            pass
    rows = []
    for d in glob.glob(SESS + "/*"):
        st = session_stats(d)
        if st:
            t = titles.get(st["sid"]) or ""
            st["title"] = t
            st["kind"] = ("subagent" if t.startswith("<system-reminder>") or "You are teammate" in t
                          else "named_clone" if t.startswith("陈小九")
                          else "ephemeral")
            st["registered"] = st["sid"] in registered
            rows.append(st)
    rows.sort(key=lambda r: -r["raw_chars"])
    total_raw = sum(r["raw_chars"] for r in rows)
    print("会话总数:", len(rows), "｜原始历史:", total_raw, "chars ≈", total_raw // 4, "tokens")
    print("蒸馏真源: MEMORY.md", mem, "B（", round(mem / max(1, total_raw) * 100, 3), "% of raw）｜claims.jsonl", claims, "B（", round(claims / max(1, total_raw) * 100, 4), "%）")
    print("上下文窗口: 262144 tokens（Strata）｜历史/窗口 =", round((total_raw // 4) / 262144, 1), "倍")
    print("\n登记状态:")
    for r in rows[:12]:
        tag = "已登记" if r["registered"] else "野分身（未登记）"
        print("  " + r["sid"] + "  " + str(r["raw_chars"]) + " chars  ≈" + str(r["tokens_est"]) + " tok  assistant占比 " + str(r["assistant_share"]) + "%  compaction " + str(r["compactions"]) + "  " + tag)
    rogue = [r for r in rows if not r["registered"]]
    named = [r for r in rows if r["kind"] == "named_clone" and not r["registered"]]
    sub = [r for r in rows if r["kind"] == "subagent"]
    ephem = [r for r in rows if r["kind"] == "ephemeral"]
    print("分类: 登记分身", len([r for r in rows if r["registered"]]), "｜命名但未登记", len(named), "｜子代理会话", len(sub), "｜临时会话", len(ephem))
    print("\n野分身数量:", len(rogue), "（未登记 = 身份不可复算，路由不可解析）")
    print("其中有名字但未登记的分身:", len(named))
    for r in named[:10]:
        print("  ", r["title"], "｜", r["sid"][:12], "｜", r["tokens_est"], "tok")
    with open("/home/cx/dptest/reports/clone-probe-ledger.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": datetime.datetime.now().astimezone().isoformat(), "sessions": len(rows),
                            "rogue": len(rogue), "raw_tokens": total_raw // 4,
                            "distill_memory_pct": round(mem / max(1, total_raw) * 100, 3),
                            "distill_claims_pct": round(claims / max(1, total_raw) * 100, 4)}, ensure_ascii=False) + "\n")
    json.dump({"ts": datetime.datetime.now().astimezone().isoformat(), "sessions": rows,
               "rogue": len(rogue), "distillation_pct_memory": round(mem / max(1, total_raw) * 100, 3),
               "distillation_pct_claims": round(claims / max(1, total_raw) * 100, 4)},
              open("/home/cx/dptest/reports/clone-probe.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    # ★ 2026-11-29T16:0x：这条同 memory-audit：**"探到 rogue 会话"是有发现（3），不是跑挂了（1）**。
    #   共用 1 的后果：memory-dream.service 每夜显 failed ⇒ 真故障也被当成"又是那个红点"。
    return 3 if rogue else 0

if __name__ == "__main__":
    sys.exit(main())
