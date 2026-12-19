#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""作业有效性：不是看干了多少活，而是看这些活有没有产出、有没有返工。

总裁 2026-11-26 12:0x：「不光是看是否是真实的作业，更要看这个作业的有效性，这么多作业
处理是真的在干活还是反复的返工，出工不出力，没结果没产出。」

四个机判指标（都有原始记录可回溯）：
  ① 产出当量  deliverables = 本次区间 git 提交数 + outbox 新文档数 + 关单数
  ② 千 token 产出 = deliverables / (tokens/1M)   —— 越低越像出工不出力
  ③ 返工率    repeat_ratio = 同一会话里「同工具+同参数」出现 ≥3 次的调用数 / 总调用数
  ④ 失败率    error_ratio = 工具结果带 error/isError 的调用数 / 总调用数

用法：python3 tools/usage-effectiveness.py --from 2026-11-23 --to 2026-11-26
"""
import argparse, collections, datetime, glob, hashlib, json, os, re, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GLOBS = ["/home/cx/.dsh-02/sessions/**/session*.jsonl.zstd", "/home/cx/.dsh/sessions/**/session*.jsonl.zstd"]


def clones():
    d = json.load(open(os.path.join(ROOT, "config/agnet/clones.json"), encoding="utf-8"))
    out = {}
    for c in d.get("clones") or []:
        sid = (c.get("sid_current") or "").replace("session-", "")
        if sid:
            out[sid] = (c.get("seat") or "?", c.get("clone_id") or "?")
    return out


def day_of(ts):
    return datetime.datetime.fromtimestamp(ts / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")


def commits(dfrom, dto):
    out = collections.Counter()
    try:
        log = subprocess.run(["git", "-C", ROOT, "log", "--since", dfrom, "--until", dto + " 23:59",
                              "--pretty=%an|%s"], capture_output=True, text=True, timeout=120).stdout
    except Exception:
        return out
    for line in log.splitlines():
        if "|" in line:
            out[line.split("|")[0].strip()] += 1
    return out


def outbox_docs(dfrom, dto):
    out = collections.Counter()
    for p in glob.glob(os.path.join(ROOT, "data/*/outbox/*")):
        try:
            st = os.stat(p)
        except OSError:
            continue
        d = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d")
        if dfrom <= d <= dto:
            seat = p.split("/data/")[1].split("/outbox/")[0]
            out[seat] += 1
    return out


def closed_tasks(dfrom, dto):
    out = collections.Counter()
    p = os.path.join(ROOT, "reports/task-registry.jsonl")
    if not os.path.exists(p):
        return out
    for line in open(p, encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if (r.get("status") or "") not in ("closed", "done", "completed"):
            continue
        d = (r.get("updated_ts") or r.get("created_ts") or "")[:10]
        if dfrom <= d <= dto:
            out[r.get("owner_seat") or "?"] += 1
    return out


def tool_stats(cmap, dfrom, dto):
    """返回 {(seat,clone): [calls, repeats, errors]}"""
    st = collections.defaultdict(lambda: [0, 0, 0])
    for g in GLOBS:
        for p in glob.glob(g, recursive=True):
            if ".bak" in os.path.basename(p):
                continue
            sid = os.path.basename(os.path.dirname(p)).replace("session-", "")
            seat, clone = cmap.get(sid, ("(未登记)", "?"))
            try:
                raw = subprocess.run(["zstd", "-dc", p], capture_output=True, timeout=180).stdout
            except Exception:
                continue
            seen = collections.Counter()
            days = []
            for line in raw.splitlines():
                if b'"tool' not in line and b'"assistant' not in line and b'"user' not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                t = o.get("type"); d = o.get("data") or {}
                ts = o.get("time") or 0
                if isinstance(ts, str):
                    try:
                        ts = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000
                    except Exception:
                        ts = 0
                if t == "assistant/message":
                    for c in ((d.get("message") or {}).get("content") or []):
                        if isinstance(c, dict) and c.get("type") == "tool-call":
                            day = day_of(ts) if ts else ""
                            if not (dfrom <= day <= dto):
                                continue
                            key = c.get("toolName") or c.get("name") or "?"
                            args = json.dumps(c.get("input") or c.get("args") or {}, sort_keys=True)[:600]
                            seen[(key, hashlib.md5(args.encode()).hexdigest())] += 1
                            st[(seat, clone)][0] += 1
                elif t in ("tool/result", "tool/error"):
                    txt = json.dumps(d, ensure_ascii=False)[:800].lower()
                    if t == "tool/error" or '"iserror": true' in txt or '"error"' in txt:
                        st[(seat, clone)][2] += 1
            rep = sum(v - 1 for v in seen.values() if v >= 3)
            st[(seat, clone)][1] += rep
    return st


def token_by_clone(dfrom, dto):
    out = collections.defaultdict(int)
    p = os.path.join(ROOT, "reports/usage/per-ag.jsonl")
    for line in open(p, encoding="utf-8"):
        r = json.loads(line)
        if not (dfrom <= r["day"] <= dto):
            continue
        out[(r["ag"], r.get("clone") or r["ag"])] += r["hit"] + r["miss"] + r["out"]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="dfrom", required=True)
    ap.add_argument("--to", dest="dto", required=True)
    a = ap.parse_args()
    cmap = clones()
    toks = token_by_clone(a.dfrom, a.dto)
    ts = tool_stats(cmap, a.dfrom, a.dto)
    cm = commits(a.dfrom, a.dto); ob = outbox_docs(a.dfrom, a.dto); cl = closed_tasks(a.dfrom, a.dto)

    rows = []
    for (seat, clone), tk in sorted(toks.items(), key=lambda x: -x[1]):
        calls, rep, err = ts.get((seat, clone), [0, 0, 0])
        dl = cm.get(seat, 0) + ob.get(seat, 0) + cl.get(seat, 0)
        rows.append({"ag": seat, "clone": clone, "tokens": tk,
                     "calls": calls, "repeat": rep, "errors": err,
                     "commits": cm.get(seat, 0), "outbox": ob.get(seat, 0), "closed": cl.get(seat, 0),
                     "deliverables": dl,
                     "per_m": (round(dl / (tk / 1e6), 3) if tk else 0),
                     "repeat_ratio": (round(rep / calls * 100, 1) if calls else 0),
                     "error_ratio": (round(err / calls * 100, 1) if calls else 0)})
    print("  %-14s %-9s %9s %7s %8s %8s %8s %8s %8s" %
          ("AG", "分身", "tokens", "调用", "产出件", "千M产出", "返工%", "失败%", "提交/文档/关单"))
    for r in rows[:10]:
        print("  %-14s %-9s %8.1fM %7d %8d %8.3f %7.1f%% %7.1f%% %5d/%d/%d" %
              (r["ag"], r["clone"], r["tokens"] / 1e6, r["calls"], r["deliverables"], r["per_m"],
               r["repeat_ratio"], r["error_ratio"], r["commits"], r["outbox"], r["closed"]))
    json.dump({"range": [a.dfrom, a.dto], "rows": rows},
              open(os.path.join(ROOT, "reports/usage/by-effectiveness.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
