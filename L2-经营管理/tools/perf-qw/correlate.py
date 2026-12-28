import re, json, subprocess, datetime
LOG="/home/cx/src/Strata/strata-q2_0.log"
recs=[]
for line in open(LOG,encoding="utf-8",errors="replace"):
    m=re.search(r"prompt (\d+) tokens = (\d+) reused \+ (\d+) read in (\d+) ms \(([\d.]+) tok/s\), (\d+) generated in (\d+) ms \(([\d.]+) tok/s\)", line)
    if m:
        recs.append(dict(prompt=int(m.group(1)),reused=int(m.group(2)),read=int(m.group(3)),
                         prefill_ms=int(m.group(4)),gen=int(m.group(6)),gen_ms=int(m.group(7)),decode=float(m.group(8))))
def sess_usage(p):
    out=subprocess.run(["zstd","-dc",p],capture_output=True).stdout
    u=[]
    for line in out.splitlines():
        try: r=json.loads(line)
        except: continue
        d=r.get("data",{})
        if r.get("type")=="assistant/message":
            u.append((r.get("time"),d.get("inputTokens"),d.get("outputTokens"),d.get("totalTokens")))
    return u
base="/home/cx/.dsh-02/sessions/--home-cx-dptest--/"
sess={}
for s in ["session-fa35b804-d9bb-47ac-b39c-13941bf60723","session-7a4269b3-4e00-4225-8596-bcb0cf9a6034","session-cf600dc4-5161-4f58-baf0-a7d367b445e8","0b50249f-9835-4fc0-a75c-1227133b9db3"]:
    try: sess[s]=sess_usage(base+s+"/session.v4.jsonl.zstd")
    except Exception as e: sess[s]=[]
print("session request counts:")
for k,v in sess.items(): print(" ",k[:20],len(v))
# match engine recs to sessions by (inputTokens, outputTokens)
matched={}
for k,v in sess.items():
    for (t,inp,outp,tot) in v:
        if inp is None: continue
        for r in recs:
            if r["prompt"]==inp and r["gen"]==outp:
                matched[(k,r["prompt"],r["gen"])]=r; break
print("\nmatched engine records to sessions:",len(matched))
for k,r in sorted(matched.items(), key=lambda x:x[1]["prompt"]):
    print(f"  {k[0][:12]} prompt={r['prompt']:>6} reused={r['reused']:>6} prefill={r['prefill_ms']:>6}ms gen={r['gen']:>5} gen_ms={r['gen_ms']:>6} decode={r['decode']:>6}")
