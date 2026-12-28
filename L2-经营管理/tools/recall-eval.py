#!/usr/bin/env python3
"""离线评估"联想式召回"：把历史会话里的真实用户消息当查询，看会召回什么、占多少 token。

不做任何写入。输出：每条查询召回条数、注入字符/token 估算、以及是否与本轮疑似相关。
"""
from __future__ import annotations
import argparse, io, json, os, sys, zstandard, urllib.request

API = os.environ.get("MEM0_API", "http://127.0.0.1:8766")
TOP_K = 5
MIN_SCORE = 0.5


def post(path, body, ag="chenxiaojiu-dp"):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json", "x-ag-id": ag})
    return json.loads(urllib.request.urlopen(req, timeout=90).read())


def load_user_msgs(log_path, limit=40):
    x = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(open(log_path, "rb").read()),
                                                   read_across_frames=True).read().decode("utf-8", "replace")
    out = []
    for line in x.splitlines():
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("type") != "user/message":
            continue
        d = o.get("data") or {}
        if (d.get("source") or {}).get("kind") != "user":
            continue
        t = "".join(c.get("text", "") for c in (d.get("content") or []) if c.get("type") == "text").strip()
        if len(t) >= 6 and not t.startswith(("<system-reminder>", "Current runtime context")):
            out.append(t)
    return out[-limit:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default="/home/cx/.dsh-02/sessions/--home-cx-dptest--/session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6/session.v4.jsonl.zstd")
    ap.add_argument("--limit", type=int, default=25)
    ap.add_argument("--ag", default="chenxiaojiu-dp")
    a = ap.parse_args()
    msgs = load_user_msgs(a.log, a.limit)
    print(f"取历史用户消息 {len(msgs)} 条（最近 {a.limit}）\n")
    total_tokens, worst, empty = 0, 0, 0
    rows = []
    for q in msgs:
        r = post("/search", {"query": q, "scope": "all", "user_id": a.ag, "limit": TOP_K}, a.ag)
        hits = [h for h in (r.get("results") or []) if float(h.get("score") or 0) >= MIN_SCORE]
        chars = sum(len(str(h.get("memory") or "")) for h in hits) + 40 * len(hits)
        tokens = chars // 2          # 中文约 2 字符/token
        total_tokens += tokens
        worst = max(worst, tokens)
        if not hits:
            empty += 1
        rows.append((q, hits, chars, tokens))
    win = 131072
    print(f"{'查询':<34}{'召回':>4}{'字符':>7}{'token':>7}  首条相关度")
    for q, hits, chars, tokens in rows:
        first = f"{float(hits[0].get('score')):.2f}" if hits else "—"
        print(f"{q[:32]:<34}{len(hits):>4}{chars:>7}{tokens:>7}  {first}")
    print(f"\n汇总：")
    print(f"  平均注入 token/轮 : {total_tokens / max(len(rows),1):.0f}")
    print(f"  最大注入 token/轮 : {worst}（占 131072 窗口的 {worst/win*100:.1f}%）")
    print(f"  完全无召回的轮次  : {empty}/{len(rows)}")
    print(f"  40 轮累计注入     : {total_tokens * 40 / max(len(rows),1):.0f} token（上下文里长期占用）")


if __name__ == "__main__":
    main()
