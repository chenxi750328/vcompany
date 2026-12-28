#!/usr/bin/env python3
"""FLASH NEXT (Strata) 逐请求复算：prefill/decode/MTP/复用率，按上下文分桶。
真源: /home/cx/src/Strata/strata-q2_0.log  (只读)
"""
import re, statistics as st, sys
LOG="/home/cx/src/Strata/strata-q2_0.log"
RE=re.compile(r"prompt (\d+) tokens = (\d+) reused \+ (\d+) read in (\d+) ms \(([0-9.]+) tok/s\), (\d+) generated in (\d+) ms \(([0-9.]+) tok/s\), drafts accepted (\d+) of (\d+)")
rows=[]
for line in open(LOG,encoding="utf-8",errors="replace"):
    m=RE.search(line)
    if m:
        p,r,x,ms,pr,g,dm,dr,da,db=(int(m.group(1)),int(m.group(2)),int(m.group(3)),int(m.group(4)),float(m.group(5)),int(m.group(6)),int(m.group(7)),float(m.group(8)),int(m.group(9)),int(m.group(10)))
        rows.append((p,r,x,ms,pr,g,dm,dr,da,db))
print("parsed serve records:",len(rows))
if not rows: sys.exit(1)
def med(v): return st.median(v) if v else None
full=[r for r in rows if r[1]==0]
hit=[r for r in rows if r[1]>0]
print(f"全量 prefill (reused=0) n={len(full)}; 命中 n={len(hit)}")
print("\n--- 全量 prefill 按上下文分桶 (FLASH NEXT, max-context 262144, kv-resident 32768, KV int8) ---")
buckets=[(0,4000),(4000,20000),(20000,60000),(60000,100000),(100000,160000),(160000,262144)]
for lo,hi in buckets:
    seg=[r for r in full if lo<=r[0]<hi]
    if seg:
        print(f"  [{lo:>6},{hi:>6}) n={len(seg):>4} prefill median={med([r[4] for r in seg]):>7.1f} tok/s  TTFT median={med([r[3]/1000 for r in seg]):>6.1f}s  decode median={med([r[7] for r in seg]):>6.1f} tok/s")
print("\n--- 命中（增量 read）分桶 ---")
for lo,hi in buckets:
    seg=[r for r in hit if lo<=r[0]<hi]
    if seg:
        print(f"  [{lo:>6},{hi:>6}) n={len(seg):>4} 增量read median={med([r[2] for r in seg]):>8.1f} tok  TTFT median={med([r[3]/1000 for r in seg]):>6.2f}s  decode median={med([r[7] for r in seg]):>6.1f} tok/s  MTP接受率 median={100*med([r[8]/r[9] for r in seg if r[9]]):>5.1f}%")
dec=[r[7] for r in rows]
print(f"\n全局 decode tok/s: n={len(dec)} median={med(dec):.1f} p10={sorted(dec)[len(dec)//10]:.1f} p90={sorted(dec)[len(dec)*9//10]:.1f}")
acc=[r[8]/r[9] for r in rows if r[9]]
print(f"MTP draft acceptance: median={100*med(acc):.1f}%")
print(f"prompt token 分布: p50={med([r[0] for r in rows])} p90={sorted([r[0] for r in rows])[len(rows)*9//10]} max={max(r[0] for r in rows)}")
