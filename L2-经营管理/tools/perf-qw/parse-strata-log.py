import re, json, sys, statistics as st
LOG="/home/cx/src/Strata/strata-q2_0.log"
recs=[]; cur={}
for line in open(LOG, encoding="utf-8", errors="replace"):
    line=line.strip()
    m=re.search(r"prompt (\d+) tokens = (\d+) reused \+ (\d+) read in (\d+) ms \(([\d.]+) tok/s\), (\d+) generated in (\d+) ms \(([\d.]+) tok/s\), drafts accepted (\d+) of (\d+), (\d+) checkpoints", line)
    if m:
        cur["prompt"]=int(m.group(1)); cur["reused"]=int(m.group(2)); cur["read"]=int(m.group(3))
        cur["prefill_ms"]=int(m.group(4)); cur["prefill_rate"]=float(m.group(5))
        cur["gen"]=int(m.group(6)); cur["gen_ms"]=int(m.group(7)); cur["decode"]=float(m.group(8))
        cur["draft_acc"]=int(m.group(9)); cur["draft_tot"]=int(m.group(10)); cur["ckpt"]=int(m.group(11))
    m2=re.search(r"KV streaming: ([\d.]+)% of (\d+) block reads hit VRAM, ([\d.]+) MiB read from RAM", line)
    if m2: cur["kv_hit"]=float(m2.group(1)); cur["kv_ram_mib"]=float(m2.group(3))
    m3=re.search(r"decode expert cache hit rate: ([\d.]+)% \((\d+) hits / (\d+) lookups\)", line)
    if m3: cur["exp_hit"]=float(m3.group(1))
    m4=re.search(r"expert tiers: GPU (\d+) hits this request", line)
    if m4: cur["gpu_exp_hits"]=int(m4.group(1))
    m5=re.search(r"resident RAM: ([\d.]+) GiB of experts in RAM, (\d+) exchanged with the VRAM tier, (\d+) blob reads from the file", line)
    if m5: cur["exp_exchanged"]=int(m5.group(2)); cur["exp_file_reads"]=int(m5.group(3))
    if "prompt " in line and cur.get("gen") is not None:
        recs.append(cur); cur={}
def pct(xs,p):
    if not xs: return None
    xs=sorted(xs); k=int(len(xs)*p/100); return xs[min(k,len(xs)-1)]
out={"n":len(recs)}
def dist(name,xs):
    out[name]={"n":len(xs),"p50":pct(xs,50),"p90":pct(xs,90),"p99":pct(xs,99),"max":max(xs),"min":min(xs),"mean":round(st.mean(xs),2)}
dist("decode_toks_per_s",[r["decode"] for r in recs])
dist("gen_tokens",[r["gen"] for r in recs])
dist("gen_ms",[r["gen_ms"] for r in recs])
dist("prefill_ms",[r["prefill_ms"] for r in recs])
dist("read_tokens",[r["read"] for r in recs])
dist("prompt_tokens",[r["prompt"] for r in recs])
dist("kv_hit",[r.get("kv_hit") for r in recs if r.get("kv_hit") is not None])
dist("exp_hit",[r.get("exp_hit") for r in recs if r.get("exp_hit") is not None])
out["reuse_ratio_mean"]=round(sum(r["reused"]/max(1,r["prompt"]) for r in recs)/len(recs),4)
out["total_gen_tokens"]=sum(r["gen"] for r in recs)
out["total_gen_ms"]=sum(r["gen_ms"] for r in recs)
out["total_prefill_ms"]=sum(r["prefill_ms"] for r in recs)
out["total_wall_ms"]=out["total_gen_ms"]+out["total_prefill_ms"]
out["big_prefill_events"]=[{k:r[k] for k in ("prompt","reused","read","prefill_ms","prefill_rate","gen")} for r in recs if r["prefill_ms"]>2000]
out["slow_decode"]=[{k:r[k] for k in ("prompt","gen","gen_ms","decode")} for r in recs if r["decode"]<40]
json.dump(out,sys.stdout,ensure_ascii=False,indent=1)
