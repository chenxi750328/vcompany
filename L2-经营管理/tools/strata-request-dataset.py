#!/usr/bin/env python3
"""把 Strata 引擎日志切成"逐请求数据集"，并用实测弹性给优化杠杆排序（不需要重启服务）。

每请求块行序： resident RAM → expert tiers → KV streaming → suffix drafts(opt)
  → conversation cache parked/restored(opt) → prompt …(汇总) → decode expert cache hit rate
输出：requests.jsonl + decode 的 Spearman 秩相关 + KV RAM 读分桶中位数模型（外推 P8/M1）
"""
from __future__ import annotations
import argparse, json, pathlib, re

R = {
    "resident": re.compile(r"resident RAM: ([\d.]+) GiB of experts in RAM, (\d+) exchanged with the VRAM tier, (\d+) blob reads"),
    "tiers": re.compile(r"expert tiers: GPU (\d+) hits this request; since the start RAM (\d+) blobs, files (\d+) blobs ([\d.]+) MB read"),
    "kv": re.compile(r"KV streaming: ([\d.]+)% of (\d+) block reads hit VRAM, ([\d.]+) MiB read from RAM"),
    "suffix": re.compile(r"suffix drafts: (\d+) windows, (\d+) of (\d+) drafts accepted"),
    "park": re.compile(r"conversation cache: parked (\d+) tokens in ([\d.]+) ms; parked=(\d+) bytes=(\d+) evictions=(\d+)"),
    "restore": re.compile(r"conversation cache: restored (\d+) tokens \((\w+)\) in ([\d.]+) ms"),
    "prompt": re.compile(r"prompt (\d+) tokens = (\d+) reused \+ (\d+) read in (\d+) ms \(([\d.]+) tok/s\), (\d+) generated in (\d+) ms \(([\d.]+) tok/s\), drafts accepted (\d+) of (\d+)"),
    "hit": re.compile(r"decode expert cache hit rate: ([\d.]+)%"),
}

def med(v):
    v = sorted(v); return v[len(v)//2] if v else None

def spear(xs, ys):
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i]); r = [0.0]*len(v); i = 0
        while i < len(order):
            j = i
            while j+1 < len(order) and v[order[j+1]] == v[order[i]]: j += 1
            avg = (i+j)/2.0 + 1
            for k in range(i, j+1): r[order[k]] = avg
            i = j+1
        return r
    if len(xs) < 5: return None
    rx, ry = rank(xs), rank(ys); n = len(xs)
    mx, my = sum(rx)/n, sum(ry)/n
    num = sum((a-mx)*(b-my) for a, b in zip(rx, ry))
    den = (sum((a-mx)**2 for a in rx) * sum((b-my)**2 for b in ry)) ** 0.5
    return num/den if den else None

def linfit(xs, ys):
    n = len(xs)
    if n < 3: return None
    mx, my = sum(xs)/n, sum(ys)/n
    sxx = sum((x-mx)**2 for x in xs)
    if not sxx: return None
    b = sum((x-mx)*(y-my) for x, y in zip(xs, ys))/sxx
    return b, my - b*mx

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default="/home/cx/src/Strata/strata-q2_0.log")
    ap.add_argument("--tail", type=int, default=20000)
    ap.add_argument("--jsonl", default="/mnt/h/runbook/strata-ab/requests.jsonl")
    a = ap.parse_args()
    lines = pathlib.Path(a.log).read_text(encoding="utf-8", errors="replace").splitlines()[-a.tail:]
    cur, recs = {}, []
    for ln in lines:
        for key, pat in R.items():
            m = pat.search(ln)
            if not m: continue
            g = m.groups()
            if key == "kv":
                cur["kv_hit_pct"] = float(g[0]); cur["kv_blocks"] = int(g[1]); cur["kv_ram_mib"] = float(g[2])
            elif key == "resident":
                cur["resident_gib"] = float(g[0]); cur["exchanged"] = int(g[1]); cur["blob_reads"] = int(g[2])
            elif key == "tiers":
                cur["gpu_hits"] = int(g[0])
            elif key == "suffix":
                cur["suffix_windows"] = int(g[0]); cur["suffix_acc"] = int(g[1]); cur["suffix_tot"] = int(g[2])
            elif key == "park":
                cur["park_ms"] = float(g[1]); cur["park_bytes"] = int(g[3]); cur["evictions"] = int(g[4])
            elif key == "restore":
                cur["restore_ms"] = float(g[2]); cur["restore_tokens"] = int(g[0])
            elif key == "prompt":
                cur.update({"ctx_tokens": int(g[0]), "reused": int(g[1]), "read": int(g[2]),
                            "prefill_ms": int(g[3]), "prefill_tps": float(g[4]),
                            "gen_tokens": int(g[5]), "decode_ms": int(g[6]), "decode_tps": float(g[7]),
                            "drafts_acc": int(g[8]), "drafts_tot": int(g[9])})
                recs.append(cur); cur = {}
            elif key == "hit" and recs:
                recs[-1]["hit_pct"] = float(g[0])
            break
    out = pathlib.Path(a.jsonl); out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for r in recs: fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    full = [r for r in recs if all(k in r for k in ("decode_tps", "kv_ram_mib", "hit_pct", "ctx_tokens"))]
    print("=== 逐请求数据集 ===")
    print(f"  请求 {len(recs)} 条（协变量齐全 {len(full)}）→ {out}")
    if not full: return 1
    y = [r["decode_tps"] for r in full]
    print(f"  decode(生成) p50 = {sorted(y)[len(y)//2]:.1f} tok/s（n={len(y)}）")
    print("\n  ── decode 与各协变量的 Spearman 秩相关（负=越大越慢）──")
    pairs = [("专家命中%", lambda r: r.get("hit_pct")), ("gen_tokens", lambda r: r.get("gen_tokens")),
             ("restore_ms", lambda r: r.get("restore_ms")), ("上下文长度", lambda r: r.get("ctx_tokens")),
             ("prefill_ms", lambda r: r.get("prefill_ms")), ("park_ms", lambda r: r.get("park_ms")),
             ("KV VRAM命中%", lambda r: r.get("kv_hit_pct")), ("KV RAM读_MiB", lambda r: r.get("kv_ram_mib")),
             ("新读token", lambda r: r.get("read")),
             ("drafts接受率", lambda r: (r["drafts_acc"]/r["drafts_tot"]) if r.get("drafts_tot") else None),
             ("suffix接受率", lambda r: (r["suffix_acc"]/r["suffix_tot"]) if r.get("suffix_tot") else None),
             ("GPU命中次数", lambda r: r.get("gpu_hits"))]
    rank_out = []
    for label, fn in pairs:
        xs, ys = [], []
        for r in full:
            v = fn(r)
            if v is None: continue
            xs.append(v); ys.append(r["decode_tps"])
        rho = spear(xs, ys)
        if rho is not None: rank_out.append((abs(rho), label, rho, len(xs)))
    for _, label, rho, n in sorted(rank_out, reverse=True):
        print(f"    {label:<14} ρ={rho:+.3f}  (n={n})")
    print("\n  ── KV RAM 读量：分桶中位数（双峰分布，最小二乘会被长尾带偏）──")
    bins = [(0,32768),(32768,65536),(65536,131072),(131072,196608),(196608,262144)]
    mids, meds = [], []
    for lo, hi in bins:
        grp = [r["kv_ram_mib"] for r in full if lo <= r["ctx_tokens"] < hi]
        if not grp: continue
        gs = sorted(grp); share = 100*sum(1 for x in grp if x > 4096)/len(grp)
        print(f"    上下文[{lo:>6},{hi:>6}) n={len(grp):>4}  中位 {med(grp):8.1f} MiB  p90 {gs[int(.9*(len(gs)-1))]:9.1f}  >4GiB {share:5.1f}%")
        mids.append((lo+hi)/2); meds.append(med(grp))
    fit = linfit(mids, meds)
    if fit: print(f"    中位数拟合：kv_ram_MiB ≈ {fit[0]:.5f} × 上下文 {fit[1]:+.1f}（{len(mids)} 桶）")
    tail = [r for r in full if r["kv_ram_mib"] > 4096]; norm = [r for r in full if r["kv_ram_mib"] <= 4096]
    print(f"\n    长尾(>4GiB/请求): {len(tail)}/{len(full)} = {100*len(tail)/len(full):.1f}%"
          + (f"｜上下文中位 {med([r['ctx_tokens'] for r in tail])}、decode 中位 {med([r['decode_tps'] for r in tail]):.1f}" if tail else ""))
    if norm:
        print(f"    常规(≤4GiB/请求): n={len(norm)}｜RAM 读中位 {med([r['kv_ram_mib'] for r in norm]):.1f} MiB｜decode 中位 {med([r['decode_tps'] for r in norm]):.1f}")
    w0, w1 = 32768, 131072
    big = [r for r in full if r["ctx_tokens"] > 1.5*w0]
    if big:
        kk = sum(r["kv_ram_mib"] for r in big)/sum(r["ctx_tokens"]-w0 for r in big)
        avg = sum(r["ctx_tokens"] for r in big)/len(big)
        print(f"    （n={len(big)}，平均上下文 {avg/1000:.0f}K，按 ∝(上下文−窗口) 反推）")
        print(f"      窗口 {w0} → {kk*(avg-w0):8.1f} MiB｜窗口 {w1} → {kk*(avg-w1):8.1f} MiB ⇒ 降 {100*(1-(avg-w1)/(avg-w0)):.0f}%｜再叠 q4_0 → {0.5*kk*(avg-w1):8.1f} MiB")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
