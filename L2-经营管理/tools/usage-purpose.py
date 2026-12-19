#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按「用途」拆每个 AG 的 token 花在哪：实际作业 / AG 间交流 / 定时唤醒 / 空转。

为什么要有：总裁 2026-11-26 11:12 指出「空转和交流开销可能有点大」。
原来看板只有总量，看不出钱花在干活还是花在互相喊话。

判据（全部有据可查，不猜）：
  交流  = 该轮的首个 user 消息带 ag-chat 发件人横幅（【发件人：）或 chat-<id>
  唤醒  = 首个 user 消息含 【小脑】/SCHEDULE REMINDER/schedule/定时巡检/TODO 到期
  空转  = 单条 assistant 输出 < 250 tokens 且该轮没有任何工具调用（纯应答/确认/客套）
  作业  = 其余（有工具调用或输出 >= 250 tokens）

口径：token = table 里的 hit+miss+out（与 per-ag 同源，均来自 message.usage）。
用法：python3 tools/usage-purpose.py --from 2026-11-23 --to 2026-11-26 [--top 8]
"""
import argparse, collections, datetime, glob, json, os, re, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GLOBS = ["/home/cx/.dsh-02/sessions/**/session*.jsonl.zstd", "/home/cx/.dsh/sessions/**/session*.jsonl.zstd"]
CHAT_RE = re.compile(r"【发件人：|chat-\d{8}-\d{6}")
WAKE_RE = re.compile(r"【小脑】|SCHEDULE REMINDER|reminder_prompt|TODO 到期|定时巡检|任务到期")


def clones():
    d = json.load(open(os.path.join(ROOT, "config/agnet/clones.json"), encoding="utf-8"))
    out = {}
    for c in d.get("clones") or []:
        sid = (c.get("sid_current") or "").replace("session-", "")
        if sid:
            out[sid] = (c.get("seat") or "?", c.get("clone_id") or "?",
                        (c.get("role") or "").split("（")[0].strip() or "?")
    return out


def day_of(ts):
    return datetime.datetime.fromtimestamp(ts / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="dfrom", required=True)
    ap.add_argument("--to", dest="dto", required=True)
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    cmap = clones()
    agg = collections.defaultdict(lambda: collections.defaultdict(int))
    for g in GLOBS:
        for p in glob.glob(g, recursive=True):
            if ".bak" in os.path.basename(p):
                continue
            sid = os.path.basename(os.path.dirname(p)).replace("session-", "")
            seat, clone, role = cmap.get(sid, ("(未登记)", "?", "?"))
            try:
                raw = subprocess.run(["zstd", "-dc", p], capture_output=True, timeout=120).stdout
            except Exception:
                continue
            last_kind = "作业"
            for line in raw.splitlines():
                if b'"type"' not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                t = o.get("type")
                d = o.get("data") or {}
                if t == "user/message":
                    txt = json.dumps(d, ensure_ascii=False)[:4000]
                    last_kind = "交流" if CHAT_RE.search(txt) else ("唤醒" if WAKE_RE.search(txt) else "作业")
                    continue
                if t != "assistant/message":
                    continue
                ts = o.get("time") or o.get("ts") or 0
                if isinstance(ts, str):
                    try:
                        ts = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000
                    except Exception:
                        ts = 0
                if not isinstance(ts, (int, float)) or ts <= 0:
                    continue
                day = day_of(ts)
                if day < a.dfrom or day > a.dto:
                    continue
                u = d.get("usage") or {}
                hit = int(u.get("cacheReadTokens") or 0)
                miss = int(u.get("inputTokens") or 0)
                out = int(u.get("outputTokens") or 0)
                toks = hit + miss + out
                msg = d.get("message") or {}
                has_tool = any(c.get("type") == "tool-call" for c in (msg.get("content") or []) if isinstance(c, dict))
                kind = "空转" if (not has_tool and out < 250) else last_kind
                k = (day, seat, clone, role)
                agg[k][kind] += toks
                agg[k]["总"] += toks
                agg[k][kind + "·次"] += 1
                agg[k]["次"] += 1

    rows = []
    for (day, seat, clone, role), v in agg.items():
        rows.append({"day": day, "ag": seat, "clone": clone, "role": role,
                     "total": v["总"], "calls": v["次"],
                     "job": v["作业"], "chat": v["交流"], "wake": v["唤醒"], "idle": v["空转"],
                     "chat_calls": v["交流·次"], "wake_calls": v["唤醒·次"], "idle_calls": v["空转·次"]})
    rows.sort(key=lambda r: -r["total"])
    if a.json:
        print(json.dumps({"rows": rows}, ensure_ascii=False))
        return
    print("  按 AG 的用途拆解（%s ~ %s，token = hit+miss+out）" % (a.dfrom, a.dto))
    print("  %-14s %-6s %10s %8s %7s %7s %7s %7s" % ("AG", "分身", "总token", "调用", "作业%", "交流%", "唤醒%", "空转%"))
    tot = collections.defaultdict(int)
    for r in rows[:a.top]:
        p = lambda k: ("%.1f" % (r[k] / r["total"] * 100)) if r["total"] else "0.0"
        print("  %-14s %-6s %10.1fM %8d %6s%% %6s%% %6s%% %6s%%"
              % (r["ag"], r["clone"], r["total"] / 1e6, r["calls"], p("job"), p("chat"), p("wake"), p("idle")))
        for k in ("total", "job", "chat", "wake", "idle"):
            tot[k] += r[k]
    if tot["total"]:
        print("  %-14s %-6s %10.1fM %8s %6.1f%% %6.1f%% %6.1f%% %6.1f%%"
              % ("合计", "", tot["total"] / 1e6, "",
                 tot["job"] / tot["total"] * 100, tot["chat"] / tot["total"] * 100,
                 tot["wake"] / tot["total"] * 100, tot["idle"] / tot["total"] * 100))
    json.dump({"range": [a.dfrom, a.dto], "rows": rows},
              open(os.path.join(ROOT, "reports/usage/by-purpose.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
