#!/usr/bin/env python3
"""Strata 引擎日志取证：把"每请求性能 / 内存代账"抽成可比较的基线指标。

用途：A/B 变体的"前/后"对比都基于同一套口径 —— 不需要重启服务即可取基线。
指标（对应目标的四指标 + 内存账）：
  prefill      : prompt N = reused + read in ms (tok/s)
  KV 流式      : block 命中率 / 从 pinned RAM 读了多少 MiB
  会话缓存     : parked/restored 耗时、bytes、evictions（丢快照=整段重算）
  专家层       : resident GiB / exchanged / blob reads / 命中率
  投机         : drafts accepted / suffix drafts
  显存         : MiB of VRAM free with everything loaded
用法：
  python3 tools/strata-perf-forensics.py [--log PATH] [--tail 400] [--json OUT]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import statistics as st

PATS = {
    "prompt": re.compile(r"prompt (\d+) tokens = (\d+) reused \+ (\d+) read in (\d+) ms \(([\d.]+) tok/s\), (\d+) generated in (\d+) ms \(([\d.]+) tok/s\), drafts accepted (\d+) of (\d+)"),
    "done": re.compile(r"\[strata\] done: (\d+) tokens in (\d+) s \(([\d.]+) tok/s\).*?expert cache ([\d.]+)% hit"),
    "think": re.compile(r"\[strata\] thinking: (\d+) of max (\d+) tokens, ([\d.]+) tok/s, (\d+) s"),
    "answer": re.compile(r"\[strata\] answering: (\d+) of max (\d+) tokens, ([\d.]+) tok/s, (\d+) s"),
    "dropped": re.compile(r"dropped (\d+) superseded copy of this conversation"),
    "verify": re.compile(r"strata verify: captured the (\d+)-token window"),
    "kvstream": re.compile(r"KV streaming: ([\d.]+)% of (\d+) block reads hit VRAM, ([\d.]+) MiB read from RAM"),
    "kvres": re.compile(r"KV streaming: (\d+) of (\d+) cells per QSA layer in VRAM, the K/V in ([\d.]+) GiB of pinned RAM"),
    "park": re.compile(r"conversation cache: parked (\d+) tokens in ([\d.]+) ms; parked=(\d+) bytes=(\d+) evictions=(\d+)"),
    "restore": re.compile(r"conversation cache: restored (\d+) tokens \((\w+)\) in ([\d.]+) ms"),
    "resident": re.compile(r"resident RAM: ([\d.]+) GiB of experts in RAM, (\d+) exchanged with the VRAM tier, (\d+) blob reads from the file"),
    "hitrate": re.compile(r"decode expert cache hit rate: ([\d.]+)%"),
    "drafts": re.compile(r"drafts accepted (\d+) of (\d+)"),
    "suffix": re.compile(r"suffix drafts: (\d+) windows, (\d+) of (\d+) drafts accepted"),
    "tiers": re.compile(r"expert tiers: GPU (\d+) hits this request; since the start RAM (\d+) blobs, files (\d+) blobs ([\d.]+) MB read"),
    "vramfree": re.compile(r"([\d]+) MiB of VRAM free with everything loaded"),
    "skip": re.compile(r"skip parking \(([^)]*)\)"),
}


def pct(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    i = max(0, min(len(xs) - 1, int(round(q * (len(xs) - 1)))))
    return xs[i]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default="/home/cx/src/Strata/strata-q2_0.log")
    ap.add_argument("--tail", type=int, default=4000, help="只看日志最后 N 行")
    ap.add_argument("--json", default="/mnt/h/runbook/strata-ab/baseline-forensics.json")
    args = ap.parse_args()

    lines = pathlib.Path(args.log).read_text(encoding="utf-8", errors="replace").splitlines()[-args.tail:]
    rec: dict[str, list] = {k: [] for k in PATS}

    # 逐行解析（保持顺序，便于算"每轮"的时延构成）
    for ln in lines:
        for key, pat in PATS.items():
            m = pat.search(ln)
            if m:
                rec[key].append(m.groups())

    def nums(key, idx, cast=float):
        out = []
        for g in rec[key]:
            try:
                out.append(cast(g[idx]))
            except Exception:
                pass
        return out

    # 按驻留档位分段：日志里 resident RAM 行标记当前档位（17.24=降级 / 22.75=满驻留）
    regime = None
    buckets: dict[str, list] = {}
    for ln in lines:
        m = PATS["resident"].search(ln)
        if m:
            regime = float(m.group(1))
        m2 = PATS["prompt"].search(ln)
        if m2:
            key = f"{regime if regime is not None else 'unknown'} GiB"
            buckets.setdefault(key, []).append(tuple(m2.groups()))

    def _agg(rows):
        rl = [tuple(r) for r in rows]
        rp = [r for r in rl if int(r[2]) > int(r[1])]
        inc = [r for r in rl if int(r[2]) <= int(r[1])]
        return {
            "requests": len(rl),
            "prefill_n": len(rp),
            "prefill_tok_s_p50": pct([float(r[4]) for r in rp], .5),
            "prefill_tok_s_max": max([float(r[4]) for r in rp], default=None),
            "incremental_wall_ms_p50": pct([int(r[3]) for r in inc], .5),
            "decode_tok_s_p50": pct([float(r[7]) for r in rl if len(r) > 7], .5),
            "generated_p50": pct([int(r[5]) for r in rl if len(r) > 5], .5),
            "reuse_ratio_p50": pct([int(r[1]) / max(1, int(r[0])) for r in rl], .5),
        }

    out_regimes = {k: _agg(v) for k, v in sorted(buckets.items(), key=lambda kv: -len(kv[1]))}
    prompts = rec["prompt"]
    # 分成"真 prefill"（read 占多数）与"增量轮"（reused 占多数）
    def _t(r):
        r = tuple(r)
        return (int(r[0]), int(r[1]), int(r[2]), int(r[3]), float(r[4]),
                int(r[5]) if len(r) > 5 else 0, int(r[6]) if len(r) > 6 else 0,
                float(r[7]) if len(r) > 7 else 0.0)
    real = [_t(r) for r in prompts if int(r[2]) > int(r[1])]
    incr = [_t(r) for r in prompts if int(r[2]) <= int(r[1])]

    out = {
        "log": args.log,
        "by_regime": out_regimes,
        "lines_scanned": len(lines),
        "requests_parsed": len(prompts),
        "prefill_real": {
            "n": len(real),
            "tok_per_s": {"min": min([r[4] for r in real], default=None),
                          "p50": pct([r[4] for r in real], .5),
                          "max": max([r[4] for r in real], default=None)},
            "read_tokens_p50": pct([r[2] for r in real], .5),
            "wall_ms_p50": pct([r[3] for r in real], .5),
            "decode_tok_s_p50": pct([r[7] for r in real if r[7] > 0], .5),
        },
        "turn_incremental": {
            "n": len(incr),
            "wall_ms_p50": pct([r[3] for r in incr], .5),
            "wall_ms_p90": pct([r[3] for r in incr], .9),
            "read_tokens_p50": pct([r[2] for r in incr], .5),
            "reused_tokens_p50": pct([r[1] for r in incr], .5),
            "reuse_ratio_p50": pct([r[1] / max(1, r[0]) for r in incr], .5),
            "decode_tok_s_p50": pct([r[7] for r in incr if r[7] > 0], .5),
            "generated_p50": pct([r[5] for r in incr], .5),
        },
        "kv_stream": {
            "vram_hit_pct_p50": pct(nums("kvstream", 0), .5),
            "ram_read_mib_p50": pct(nums("kvstream", 2), .5),
            "ram_read_mib_max": max(nums("kvstream", 2), default=None),
            "pinned_gib": nums("kvres", 2)[-1] if rec["kvres"] else None,
        },
        "conversation_cache": {
            "park_ms_p50": pct(nums("park", 1), .5),
            "restore_ms_p50": pct(nums("restore", 2), .5),
            "evictions_last": int(rec["park"][-1][4]) if rec["park"] else None,
            "evicted_snapshots": sum(1 for g in rec["park"] if int(g[4]) > 0),
            "skip_parking": len(rec["skip"]),
            "parked_tokens_p50": pct(nums("park", 0, int), .5),
            "restored_tokens_p50": pct(nums("restore", 0, int), .5),
        },
        "experts": {
            "resident_gib_last": float(rec["resident"][-1][0]) if rec["resident"] else None,
            "blob_reads_last": int(rec["resident"][-1][2]) if rec["resident"] else None,
            "exchanged_last": int(rec["resident"][-1][1]) if rec["resident"] else None,
            "hit_pct_p50": pct(nums("hitrate", 0), .5),
            "hit_pct_min": min(nums("hitrate", 0), default=None),
            "gpu_hits_per_req_p50": pct(nums("tiers", 0, int), .5),
        },
        "speculation": {
            "accept_pct": (100 * sum(int(g[0]) for g in rec["drafts"]) / max(1, sum(int(g[1]) for g in rec["drafts"]))
                           if rec["drafts"] else None),
            "suffix_accept_pct": (100 * sum(int(g[1]) for g in rec["suffix"]) / max(1, sum(int(g[2]) for g in rec["suffix"]))
                                  if rec["suffix"] else None),
        },
        "vram_free_mib_last": int(rec["vramfree"][-1][0]) if rec["vramfree"] else None,
        "decode": {
            "generated_tok_s_p50": pct(nums("prompt", 7), .5),
            "generated_tok_s_min": min(nums("prompt", 7), default=None),
            "done_tok_s_p50": pct(nums("done", 2), .5),
            "done_hit_pct_p50": pct(nums("done", 3), .5),
            "thinking_tok_s_p50": pct(nums("think", 2), .5),
            "thinking_n": len(rec["think"]),
            "answering_tok_s_p50": pct(nums("answer", 2), .5),
            "answering_n": len(rec["answer"]),
            "drafts_accept_pct": (100 * sum(int(g[8]) for g in rec["prompt"]) / max(1, sum(int(g[9]) for g in rec["prompt"]))
                                  if rec["prompt"] and len(rec["prompt"][0]) > 9 else None),
        },
        "cache_churn": {
            "dropped_superseded_total": sum(int(g[0]) for g in rec["dropped"]),
            "dropped_events": len(rec["dropped"]),
            "verify_windows": len(rec["verify"]),
            "verify_median_tokens": pct(nums("verify", 0, int), .5),
        },
    }

    # 每轮固定开销估算：park + restore
    if out["conversation_cache"]["park_ms_p50"] and out["conversation_cache"]["restore_ms_p50"]:
        out["turn_overhead_ms_p50"] = round(out["conversation_cache"]["park_ms_p50"] +
                                           out["conversation_cache"]["restore_ms_p50"], 1)
    else:
        out["turn_overhead_ms_p50"] = None

    pathlib.Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(args.json).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    print("=== Strata 日志取证基线 ===")
    for k, v in out_regimes.items():
        print(f"  档位[{k}] 请求 {v['requests']}｜真 prefill n={v['prefill_n']} p50={v['prefill_tok_s_p50']} tok/s"
              f"（max {v['prefill_tok_s_max']}）｜增量轮墙钟 p50={v['incremental_wall_ms_p50']} ms")
    print(f"  日志: {args.log}（扫 {out['lines_scanned']} 行，解析请求 {out['requests_parsed']} 条）")
    pr = out["prefill_real"]
    print(f"  真 prefill: n={pr['n']}  tok/s min/p50/max = {pr['tok_per_s']['min']}/{pr['tok_per_s']['p50']}/{pr['tok_per_s']['max']}"
          f"  (read 中位 {pr['read_tokens_p50']} tok, 墙钟中位 {pr['wall_ms_p50']} ms)")
    ti = out["turn_incremental"]
    print(f"  增量轮    : n={ti['n']}  墙钟 p50={ti['wall_ms_p50']} ms / p90={ti['wall_ms_p90']} ms"
          f"  复用率中位 {ti['reuse_ratio_p50']:.4f}")
    ks = out["kv_stream"]
    print(f"  KV 流式   : VRAM 命中中位 {ks['vram_hit_pct_p50']}%  每请求从 RAM 读中位 {ks['ram_read_mib_p50']} MiB"
          f"（最大 {ks['ram_read_mib_max']}）  pinned {ks['pinned_gib']} GiB")
    cc = out["conversation_cache"]
    print(f"  会话缓存  : park p50={cc['park_ms_p50']} ms  restore p50={cc['restore_ms_p50']} ms"
          f"  → 每轮固定开销 ≈ {out['turn_overhead_ms_p50']} ms")
    print(f"              evictions 末值={cc['evictions_last']}  发生驱逐的轮次={cc['evicted_snapshots']}"
          f"  停放被拒={cc['skip_parking']} 次")
    ex = out["experts"]
    print(f"  专家层    : 驻留 {ex['resident_gib_last']} GiB  blob 读末值={ex['blob_reads_last']}"
          f"  命中率 p50={ex['hit_pct_p50']}%（最低 {ex['hit_pct_min']}%）  GPU 命中/请求 p50={ex['gpu_hits_per_req_p50']}")
    sp = out["speculation"]
    print(f"  投机      : 接受率 {None if sp['accept_pct'] is None else round(sp['accept_pct'],1)}%"
          f"  suffix draft 接受率 {None if sp['suffix_accept_pct'] is None else round(sp['suffix_accept_pct'],1)}%")
    dc = out["decode"]
    print(f"  decode    : 长上下文生成 {dc['generated_tok_s_p50']} tok/s（min {round(dc['generated_tok_s_min'],1) if dc['generated_tok_s_min'] else None}）"
          f"｜done 口径 p50 {dc['done_tok_s_p50']} tok/s（命中 {dc['done_hit_pct_p50']}%）")
    print(f"  阶段分解  : thinking p50 {dc['thinking_tok_s_p50']} tok/s (n={dc['thinking_n']})"
          f"｜answering p50 {dc['answering_tok_s_p50']} tok/s (n={dc['answering_n']})｜drafts 接受 {None if dc['drafts_accept_pct'] is None else round(dc['drafts_accept_pct'],1)}%")
    ch = out["cache_churn"]
    print(f"  缓存churn : 被取代副本 {ch['dropped_superseded_total']} 份/{ch['dropped_events']} 次事件｜verify 窗口 {ch['verify_windows']} 次（中位 {ch['verify_median_tokens']} token）")
    print(f"  显存空闲末值: {out['vram_free_mib_last']} MiB")
    print(f"  → JSON: {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
