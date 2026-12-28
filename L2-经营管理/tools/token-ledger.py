#!/usr/bin/env python3
"""token-ledger v1 —— 按 AG / TASK / RUN / 会话 四维统计 token

数据源（唯一真源，不读会话文件）：
  reviews-site/data/subagent-routes.json —— 每个 session 的累计
  requests / inputTokens / outputTokens / model / provider / updatedAt（宿主插件实计数）

分桶（互斥，加总 = 当天该 session 的 meter 增量）：
  run     —— run_start→终态 窗口内该 session 的增量
  session —— 同一 session 的增量 − 当日已归属 run 增量（人机对话、巡检、非任务入口）

用法：
  token-ledger.py snapshot                 # 记录当前各 session 基线（建议每 5 分钟或日切跑）
  token-ledger.py attribute --run <run_id> # 把该 run 窗口的增量写入账本（run-layer 终态时调用）
  token-ledger.py report [--day YYYY-MM-DD] [--by ag|task|run|bucket|session]
  token-ledger.py dag                      # 当日四维汇总（含非任务桶）
"""
import json, os, sys, time, datetime, argparse, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
METER = os.path.join(ROOT, "reviews-site/data/subagent-routes.json")
RUNS = os.path.join(ROOT, "data/dispatch/runs.jsonl")
LEDGER = os.path.join(ROOT, "data/dispatch/token-ledger.jsonl")
BASE = os.path.join(ROOT, "data/dispatch/token-baseline.json")
SESSIONS = os.path.join(ROOT, "config/dispatch/sessions.json")
OFFICIAL = os.path.join(ROOT, "reports/deepseek-official.json")


def now():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def load_json(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def meter():
    rows = load_json(METER, [])
    out = {}
    for r in rows:
        sid = r.get("sessionId")
        if not sid:
            continue
        out[sid] = r
    return out


def sid_map():
    """sessionId（不带 session- 前缀）→ 席位显示名（真源：sessions.json + smartag-roster.json）"""
    m = {}
    ag2disp = {}
    ros = load_json(os.path.join(ROOT, "reports/smartag-roster.json"), {})
    for a in (ros.get("agents") or []):
        ag2disp[a.get("ag")] = a.get("display") or a.get("ag")
    sess = (load_json(SESSIONS, {}) or {}).get("sessions") or {}
    if isinstance(sess, dict):
        for ag, sid in sess.items():
            sid0 = str(sid).replace("session-", "")
            if sid0:
                m[sid0] = ag2disp.get(ag) or ag
    # 补：preset 名反查席位（sessions.json 未登记的编制席位会话，如 陈方锦/陈方弦/VP）
    for sid0, meta in (load_json(os.path.join(ROOT, "reviews-site/data/session-names.json"), {}) or {}).items():
        if sid0 in m:
            continue
        preset = str((meta or {}).get("preset") or "")
        if preset.startswith("vcompany-"):
            ag = preset[len("vcompany-"):]
            if ag in ag2disp:
                m[sid0.replace("session-", "")] = ag2disp[ag]
    # 补：dsh-rpc list（活体真源，sid + preset + 标题），覆盖 sessions.json 未登记的席位/分身
    try:
        import subprocess as _sp
        out = _sp.run(["node", os.path.join(ROOT, "tools/dsh-rpc.mjs"), "list"],
                      capture_output=True, text=True, timeout=45).stdout
        for line in (out or "").splitlines():
            parts = line.split("\t")
            if len(parts) < 4 or not parts[0].startswith("session-"):
                continue
            sid0 = parts[0].replace("session-", "")
            if sid0 in m:
                continue
            preset = ""
            title = ""
            for pt in parts[1:]:
                if pt.startswith("preset="):
                    preset = pt[len("preset="):]
                elif not pt.startswith(("blank=", "running=")):
                    title = pt
            ag = preset[len("vcompany-"):] if preset.startswith("vcompany-") else ""
            label = ag2disp.get(ag) or ag
            if title.startswith("陈小九"):
                label = "陈小九-VP" if "VP" in title else ("陈小九-CTO/DP" if "CTO" in title or "DP" in title else label)
            if label:
                m[sid0] = label
    except Exception:
        pass
    return m


# 价目（CNY / token）：local=0；deepseek 用仓库价目表（input 未拆命中，取 miss 价作上限）
PRICE = {"deepseek-official": {"in": 1e-6, "out": 4e-6}, "deepseek-t2": {"in": 1e-6, "out": 4e-6},
         "openrouter": {"in": 1e-6, "out": 4e-6}, "cursor-sdk": {"in": 0.0, "out": 0.0},
         "cursor": {"in": 0.0, "out": 0.0}, "cursor-bridge": {"in": 0.0, "out": 0.0},
         "cursor-sdk-proxy": {"in": 0.0, "out": 0.0}, "ollama": {"in": 0.0, "out": 0.0},
         "strata": {"in": 0.0, "out": 0.0}, "flash-next": {"in": 0.0, "out": 0.0}}


def cost_of(provider, tin, tout):
    pr = PRICE.get(str(provider)) or PRICE.get("deepseek-official")
    return round(int(tin) * pr["in"] + int(tout) * pr["out"], 6)


NAMES = os.path.join(ROOT, "reviews-site/data/session-names.json")


def lineage():
    """sessionId → {parent, depth}（真源：reviews-site/data/session-names.json）"""
    return load_json(NAMES, {}) or {}


def lineage_of(sid):
    d = lineage().get(sid) or lineage().get("session-" + sid) or {}
    return {"parent": str(d.get("parent") or "").replace("session-", ""), "depth": int(d.get("depth") or 0)}


def runs():
    """runs.jsonl：同一 run_id 多行，后行覆盖"""
    out = {}
    try:
        for line in open(RUNS, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            rid = r.get("run_id")
            if rid:
                out[rid] = {**out.get(rid, {}), **r}
    except FileNotFoundError:
        pass
    return out


def snap():
    """记录各 session 当前累计计数（含日期，供日切归属）"""
    cur = meter()
    prev = load_json(BASE, {})
    today = datetime.date.today().isoformat()
    prev.setdefault("_days", {})
    row = {"ts": now(), "sessions": {sid: {"in": int(r.get("inputTokens") or 0), "out": int(r.get("outputTokens") or 0), "req": int(r.get("requests") or 0), "model": r.get("model"), "provider": r.get("provider")} for sid, r in cur.items()}}
    prev["current"] = row
    prev["_days"].setdefault(today, row)  # 当天首见即日初基线
    json.dump(prev, open(BASE, "w", encoding="utf-8"), ensure_ascii=False)
    return row


def append(row):
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def base_of(sid):
    b = load_json(BASE, {}).get("current") or {}
    return (b.get("sessions") or {}).get(sid) or (b.get("sessions") or {}).get("session-" + sid)


def attribute_run(run_id):
    r = runs().get(run_id)
    if not r:
        return {"ok": False, "error": "未知 run"}
    sid = str(r.get("session") or "").replace("session-", "")
    cur = meter().get(sid)
    if not cur:
        return {"ok": False, "error": "meter 无该 session（可能非宿主插件计数）", "sid": sid}
    b = r.get("token_base") or base_of(sid) or {"in": 0, "out": 0, "req": 0}
    din = int(cur.get("inputTokens") or 0) - int(b.get("in") or 0)
    dout = int(cur.get("outputTokens") or 0) - int(b.get("out") or 0)
    dreq = int(cur.get("requests") or 0) - int(b.get("req") or 0)
    if din < 0 or dout < 0:  # 会话换代/计数重置
        din, dout, dreq = 0, 0, 0
    ag = sid_map().get(sid) or r.get("ag")
    row = {"t": now(), "kind": "run", "ag": ag, "session": sid, "task": r.get("task"), "run_id": run_id,
           "state": r.get("state"), "model": cur.get("model"), "provider": cur.get("provider"),
           "in": din, "out": dout, "requests": dreq, "cost_cny": cost_of(cur.get("provider"), din, dout),
           "note": "基线=run 起点快照" if r.get("token_base") else "基线缺失，退回最近一次 snapshot"}
    append(row)
    return {"ok": True, **row}


def day_report(day=None, by="bucket"):
    day = day or datetime.date.today().isoformat()
    rows = [json.loads(l) for l in open(LEDGER, encoding="utf-8") if l.strip()] if os.path.exists(LEDGER) else []
    day_rows = [r for r in rows if str(r.get("t", "")).startswith(day)]
    # session 桶 = 当日 meter 增量 − 当日 run 增量
    today_base = (load_json(BASE, {}).get("_days") or {}).get(day) or {}
    cur = meter()
    attrib = collections.defaultdict(lambda: {"in": 0, "out": 0, "req": 0})
    for r in day_rows:
        a = attrib[r.get("session")]
        a["in"] += int(r.get("in") or 0); a["out"] += int(r.get("out") or 0); a["req"] += int(r.get("requests") or 0)
    smap = sid_map()
    sess_rows = []
    for sid, c in cur.items():
        b = ((today_base.get("sessions") or {}).get(sid)) or {"in": 0, "out": 0, "req": 0}
        din = int(c.get("inputTokens") or 0) - int(b.get("in") or 0)
        dout = int(c.get("outputTokens") or 0) - int(b.get("out") or 0)
        dreq = int(c.get("requests") or 0) - int(b.get("req") or 0)
        if din <= 0 and dout <= 0:
            continue
        a = attrib.get(sid) or {"in": 0, "out": 0, "req": 0}
        lin = lineage_of(sid)
        # 未登记编制席位的会话一律算子代理/派生入口（无法归属到某席位）
        is_sub = bool(lin["parent"]) or lin["depth"] > 0 or (sid not in smap)
        sess_rows.append({"ag": smap.get(sid) or "?", "session": sid, "in": din - a["in"], "out": dout - a["out"],
                          "req": dreq - a["req"], "model": c.get("model"),
                          "bucket": "subagent" if is_sub else "session_entry",
                          "attributable_to": (smap.get(lin["parent"]) or lin["parent"] or None) if is_sub else None,
                          "depth": lin["depth"]})
    buckets = collections.defaultdict(lambda: {"in": 0, "out": 0, "req": 0, "n": 0})
    for r in day_rows:
        k = r.get("ag") if by in ("ag", "bucket") else str(r.get(by))
        b = buckets[k]; b["in"] += int(r.get("in") or 0); b["out"] += int(r.get("out") or 0); b["req"] += int(r.get("requests") or 0); b["n"] += 1
    if by == "bucket":
        for r in day_rows:
            buckets["run 层（已归属 RUN）"]["in"] += 0  # 占位，下面单独汇总
    return {"day": day, "attributed": day_rows, "session_only": sess_rows, "buckets": dict(buckets)}


def export(a=None):
    """导出看板用 JSON（自动采集：snapshot 之后跑）"""
    rep = day_report((a.day if a else None))
    att = rep["attributed"]
    byag = collections.defaultdict(lambda: {"in": 0, "out": 0, "runs": 0, "cost_cny": 0.0})
    bytask = collections.defaultdict(lambda: {"in": 0, "out": 0, "runs": 0, "cost_cny": 0.0})
    for r in att:
        for key, dst in ((r.get("ag") or "?", byag), (r.get("task") or "（无单）", bytask)):
            b = dst[key]; b["in"] += int(r.get("in") or 0); b["out"] += int(r.get("out") or 0)
            b["runs"] += 1; b["cost_cny"] += float(r.get("cost_cny") or 0)
    for v in list(byag.values()) + list(bytask.values()):
        v["cost_cny"] = round(v["cost_cny"], 4)
    sess = sorted(rep["session_only"], key=lambda x: -x["in"])
    out = {"generated": now(), "day": rep["day"], "source": "subagent-routes.json（宿主插件实计数）+ token-ledger.jsonl",
           "run_bucket": {"runs": len(att), "in": sum(int(r.get("in") or 0) for r in att),
                          "out": sum(int(r.get("out") or 0) for r in att),
                          "cost_cny": round(sum(float(r.get("cost_cny") or 0) for r in att), 4),
                          "by_ag": dict(sorted(byag.items(), key=lambda x: -x[1]["in"])),
                          "by_task": dict(sorted(bytask.items(), key=lambda x: -x[1]["in"])[:20])},
           "session_bucket": {
               "entry": {"sessions": sum(1 for r in sess if r.get("bucket") != "subagent"),
                         "in": sum(r["in"] for r in sess if r.get("bucket") != "subagent"),
                         "out": sum(r["out"] for r in sess if r.get("bucket") != "subagent"),
                         "rows": [r for r in sess if r.get("bucket") != "subagent"][:30]},
               "subagent": {"sessions": sum(1 for r in sess if r.get("bucket") == "subagent"),
                            "in": sum(r["in"] for r in sess if r.get("bucket") == "subagent"),
                            "out": sum(r["out"] for r in sess if r.get("bucket") == "subagent"),
                            "by_attributable_to": {},
                            "rows": [r for r in sess if r.get("bucket") == "subagent"][:30]}},
           "attribution_rule": "总裁 2026-11-23 15:45 裁定 B：子代理 token 单列 subagent 桶，并用 attributable_to 标注发起人；三种口径（run / session_entry / subagent）互斥可加总",
           "note": "两级桶互斥：run=派单执行；session=人机对话/巡检/非任务入口。成本 local 计 0，deepseek 输入按 miss 价=上限。"}
    by_attr = collections.defaultdict(lambda: {"in": 0, "out": 0, "sessions": 0})
    for r in sess:
        if r.get("bucket") == "subagent":
            k = r.get("attributable_to") or "（未知发起人）"
            b = by_attr[k]; b["in"] += r["in"]; b["out"] += r["out"]; b["sessions"] += 1
    out["session_bucket"]["subagent"]["by_attributable_to"] = dict(sorted(by_attr.items(), key=lambda x: -x[1]["in"]))
    dst = os.path.join(ROOT, "reviews-site/data/token-usage.json")
    json.dump(out, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"exported": dst, "run_in": out["run_bucket"]["in"], "entry_in": out["session_bucket"]["entry"]["in"],
                                              "subagent_in": out["session_bucket"]["subagent"]["in"]}, ensure_ascii=False))
    return 0


def fmt(n):
    return f"{n/1e6:.2f}M" if n >= 1e6 else f"{n/1e3:.1f}k"


def cmd_report(a):
    rep = day_report(a.day, a.by)
    att = rep["attributed"]
    tin = sum(int(r.get("in") or 0) for r in att); tout = sum(int(r.get("out") or 0) for r in att)
    sin = sum(r["in"] for r in rep["session_only"]); sout = sum(r["out"] for r in rep["session_only"])
    print(f"== {rep['day']} token 统计 ==")
    print(f"RUN/TASK 桶：{len(att)} 条 run，in {fmt(tin)} out {fmt(tout)}")
    byag = collections.defaultdict(lambda: [0, 0, 0])
    for r in att:
        k = r.get("ag") or "?"
        byag[k][0] += int(r.get("in") or 0); byag[k][1] += int(r.get("out") or 0); byag[k][2] += 1
    for k, v in sorted(byag.items(), key=lambda x: -x[1][0]):
        print(f"   {k:<16} in {fmt(v[0]):>9} out {fmt(v[1]):>8} runs {v[2]}")
    cy = sum(float(r.get("cost_cny") or 0) for r in att)
    print(f"   归属成本 ¥{cy:.4f}（local 计 0；deepseek 输入按 miss 价上限）")
    print(f"\n会话入口桶（非 TASK/RUN）：{len(rep['session_only'])} 个 session，in {fmt(sin)} out {fmt(sout)}")
    for r in sorted(rep["session_only"], key=lambda x: -x["in"])[:8]:
        print(f"   {str(r['ag'])[:16]:<16} in {fmt(r['in']):>9} out {fmt(r['out']):>8} req {r['req']:>6}")
    print(f"\n合计 in {fmt(tin+sin)} out {fmt(tout+sout)}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("snapshot").set_defaults(fn=lambda a: (snap(), print("已记录基线"))[1])
    p = sub.add_parser("attribute"); p.add_argument("--run", required=True)
    p.set_defaults(fn=lambda a: print(json.dumps(attribute_run(a.run), ensure_ascii=False)))
    p = sub.add_parser("report"); p.add_argument("--day"); p.add_argument("--by", default="bucket")
    p.set_defaults(fn=cmd_report)
    p = sub.add_parser("export"); p.add_argument("--day"); p.set_defaults(fn=export)
    p = sub.add_parser("dag"); p.add_argument("--day"); p.set_defaults(fn=cmd_report)
    a = ap.parse_args()
    sys.exit(a.fn(a) or 0)


if __name__ == "__main__":
    main()
