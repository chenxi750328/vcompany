#!/usr/bin/env python3
"""WO-REV-ENG数据刷新 · ENG 原始数据复算（拟答复草稿的证据脚本）

复算三个后端（不只 QW27B）：
  A) ollama qwen3.8:27b（稠密 27B）      ← 01-concept K2 #1 现有唯一证据源
  B) Strata qwen3.8-flash-next-q2_0（MoE FLASH NEXT） ← 批注 #27 要求补充
  C) Cursor 通道（云端 CLI/桥/SDK）      ← 批注 #27 要求补充

只读真源：
  /home/cx/dptest/benchmarks/tokbench.log
  /home/cx/src/Strata/strata-q2_0.log
  /home/cx/dptest/reviews-site/data/usage-ledger.jsonl
  /home/cx/dptest/reviews-site/data/gateway-log.jsonl
  /home/cx/dptest/.cursor-gw/*.txt   (cursor-agent stream-json 原始落盘)

用法: python3 eng-refresh-recompute.py
"""
from __future__ import annotations
import json
import re
import statistics as st
from pathlib import Path

TOKBENCH = Path("/home/cx/dptest/benchmarks/tokbench.log")
STRATA_LOG = Path("/home/cx/src/Strata/strata-q2_0.log")
LEDGER = Path("/home/cx/dptest/reviews-site/data/usage-ledger.jsonl")
GWLOG = Path("/home/cx/dptest/reviews-site/data/gateway-log.jsonl")
CURSOR_GW = Path("/home/cx/dptest/.cursor-gw")


def med(xs):
    return st.median(xs) if xs else None


def pct(xs, q):
    if not xs:
        return None
    s = sorted(xs)
    return s[min(len(s) - 1, int(len(s) * q))]


def section(title):
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


# ---------- A) QW27B (ollama, dense) ----------
def qw27b():
    section("A) QW27B  ollama qwen3.8:27b  (tokbench.log, 42,010-token 同输入)")
    rows = [json.loads(l) for l in TOKBENCH.read_text(encoding="utf-8").splitlines() if l.strip()]
    by = {}
    for r in rows:
        by.setdefault(r["model"], []).append(r)
    for m, v in by.items():
        dec = [x["tok_per_s"] for x in v]
        pre = [x["prefill_tok_per_s"] for x in v]
        print(f"  {m}: n={len(v)} prompt={set(x['prompt_tokens'] for x in v)} "
              f"decode mean={st.mean(dec):.2f} [{min(dec):.2f}–{max(dec):.2f}] "
              f"prefill mean={st.mean(pre):.2f}")
    a = st.mean([x["tok_per_s"] for x in by["qwen3.8:27b-64k"]])
    b = st.mean([x["tok_per_s"] for x in by["qwen3.8:27b-128k"]])
    pa = st.mean([x["prefill_tok_per_s"] for x in by["qwen3.8:27b-64k"]])
    pb = st.mean([x["prefill_tok_per_s"] for x in by["qwen3.8:27b-128k"]])
    print(f"  decode ratio 64k/128k = {a/b:.2f}x   (K2 #1 声称 3.6–4.4x)")
    print(f"  prefill ratio 64k/128k = {pa/pb:.2f}x")
    return {"decode_ratio": a / b, "prefill_ratio": pa / pb}


# ---------- B) FLASH NEXT (Strata, MoE) ----------
SERVE_RE = re.compile(
    r"prompt (\d+) tokens = (\d+) reused \+ (\d+) read in (\d+) ms \(([0-9.]+) tok/s\)"
)
GEN_RE = re.compile(r"strata generate:.*?([0-9.]+) tok/s")


def flashnext():
    section("B) FLASH NEXT  Strata qwen3.8-flash-next-q2_0 (strata-q2_0.log)")
    serve = []
    for line in STRATA_LOG.read_text(encoding="utf-8", errors="replace").splitlines():
        m = SERVE_RE.search(line)
        if m:
            prompt, reused, read, ms, rate = (
                int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), float(m.group(5))
            )
            serve.append((prompt, reused, read, ms, rate))
    print(f"  serve 记录总数 = {len(serve)}")
    big = [r for r in serve if r[0] >= 20000]
    print(f"  prompt>=20k 记录 = {len(big)}")
    print(f"  reused>0 记录 = {sum(1 for r in serve if r[1] > 0)} / {len(serve)} "
          f"({100 * sum(1 for r in serve if r[1] > 0) / len(serve):.1f}%)")
    print(f"  reused>0 (大 prompt) = {sum(1 for r in big if r[1] > 0)} / {len(big)}")
    hit = [r[1] / r[0] for r in serve if r[1] > 0]
    print(f"  命中时的前缀复用率: median={100 * med(hit):.1f}%  max={100 * max(hit):.1f}%")
    pre = [r[4] for r in big]
    ttft = [r[3] / 1000 for r in big]
    print(f"  prefill tok/s: median={med(pre):.1f} mean={st.mean(pre):.1f} "
          f"min={min(pre):.1f} max={max(pre):.1f}")
    print(f"  全量 prefill 时延(s): median={med(ttft):.1f} p90={pct(ttft, 0.9):.1f} max={max(ttft):.1f}")
    print(f"  prompt token: median={med([r[0] for r in big])} max={max(r[0] for r in big)}")
    # 分桶：命中 vs 未命中
    h = [r for r in big if r[1] > 0]
    n = [r for r in big if r[1] == 0]
    if h and n:
        print(f"  命中桶 n={len(h)}: 增量 read median={med([r[2] for r in h])} tok, "
              f"prefill 时延 median={med([r[3] / 1000 for r in h]):.2f}s")
        print(f"  未命中桶 n={len(n)}: 全量 read median={med([r[2] for r in n])} tok, "
              f"prefill 时延 median={med([r[3] / 1000 for r in n]):.1f}s")
    # 上下文长度 vs 时延（是否像 27B 那样「窗口档位」决定速度）
    print("  上下文长度分桶（未命中全量 prefill）:")
    buckets = [(0, 20000), (20000, 40000), (40000, 60000), (60000, 80000), (80000, 120000)]
    for lo, hi in buckets:
        seg = [r for r in serve if lo <= r[0] < hi and r[1] == 0]
        if seg:
            print(f"    [{lo:>6},{hi:>6}) n={len(seg):>4} prefill median={med([r[4] for r in seg]):.1f} tok/s "
                  f"时延 median={med([r[3] / 1000 for r in seg]):.1f}s")
    gens = []
    for line in STRATA_LOG.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("strata generate:"):
            m = re.search(r"([0-9.]+) tok/s", line)
            if m:
                gens.append(float(m.group(1)))
    if gens:
        print(f"  generate 解码 tok/s: n={len(gens)} median={med(gens):.1f} mean={st.mean(gens):.1f} "
              f"p10={pct(gens, 0.1):.1f} p90={pct(gens, 0.9):.1f}")
    return {"serve_records": len(serve), "prefill_median": med(pre), "decode_median": med(gens)}


# ---------- C) Cursor 通道 ----------
def cursor():
    section("C) Cursor 通道（云端 CLI / 桥 / SDK）")
    led = [json.loads(l) for l in LEDGER.read_text(encoding="utf-8").splitlines() if l.strip()]
    cur = [r for r in led if (r.get("backend") or "").startswith("cursor")]
    print(f"  usage-ledger 中 cursor 会话 = {len(cur)} / {len(led)}")
    for r in cur:
        print(f"    backend={r['backend']} model={r['model']} turns={r['turns']} steps={r['steps']} "
              f"chars_assistant={r['chars_assistant']} tokens_out_est={r['tokens_out_est']} "
              f"tokens_in_est={r['tokens_in_est']} compactions={r['compactions']}")
    gw = [json.loads(l) for l in GWLOG.read_text(encoding="utf-8").splitlines() if l.strip()]
    print(f"  gateway-log.jsonl 记录 = {len(gw)}")
    for r in gw:
        print(f"    route={r.get('route')} kind={r.get('kind')} latency_s={r.get('latency_s')} "
              f"in={r.get('input_tokens')} out={r.get('output_tokens')}")
    # cursor-agent stream-json 原始落盘：duration_ms / usage
    recs = []
    for p in sorted(CURSOR_GW.glob("p-*.txt")):
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        for line in txt.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            res = d.get("result") or {}
            if isinstance(res, dict) and res.get("duration_ms"):
                recs.append({
                    "file": p.name,
                    "duration_ms": res.get("duration_ms"),
                    "api_ms": res.get("duration_api_ms"),
                    "in": (res.get("usage") or {}).get("input_tokens"),
                    "out": (res.get("usage") or {}).get("output_tokens"),
                    "cache_read": (res.get("usage") or {}).get("cacheReadInputTokens"),
                })
    print(f"  cursor-agent stream-json 原始记录 = {len(recs)}")
    for r in recs:
        print(f"    {r['file']} duration_ms={r['duration_ms']} api_ms={r['api_ms']} "
              f"in={r['in']} out={r['out']} cache_read={r['cache_read']}")
    if recs:
        dur = [r["duration_ms"] for r in recs]
        api = [r["api_ms"] for r in recs if r["api_ms"]]
        print(f"  墙钟 duration_ms: median={med(dur)} mean={st.mean(dur):.0f} max={max(dur)}")
        if api:
            print(f"  云端 api_ms: median={med(api)} mean={st.mean(api):.0f} max={max(api)}")
            print(f"  本地固定开销 (duration-api): median={med([a['duration_ms'] - a['api_ms'] for a in recs if a['api_ms']])} ms")
    return {"cursor_sessions": len(cur), "cursor_agent_records": len(recs)}


if __name__ == "__main__":
    qw = qw27b()
    fn = flashnext()
    cu = cursor()
    section("D) 跨后端对照（K2 #1 结论是否成立）")
    print(f"  QW27B 64k→128k decode 退化 = {qw['decode_ratio']:.2f}x")
    print(f"  FLASH NEXT prefill median = {fn['prefill_median']} tok/s；decode median = {fn['decode_median']} tok/s")
    print(f"  Cursor 原始记录 = {cu['cursor_agent_records']} 条（云端，无本地窗口档位代价）")
