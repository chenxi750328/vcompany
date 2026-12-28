import json, os, subprocess, sys, tempfile
# check-receipt 只认 data/<owner>/outbox/<task>.json，无 --outbox 开关 ⇒ 用真实目录 + 唯一文件名，测完删
TASK="TSK-DEL-TCRPROBE"
OUT=os.path.join("/home/cx/dptest","data","chenzhengqi","outbox"); os.makedirs(OUT,exist_ok=True)
REC=os.path.join(OUT,TASK+".json")
import atexit
atexit.register(lambda: os.path.exists(REC) and os.remove(REC))
def write(rec):
    open(REC,"w",encoding="utf-8").write(json.dumps(rec,ensure_ascii=False))
def run():
    return subprocess.run([sys.executable,"tools/check-receipt.py","--owner","chenzhengqi","--task",TASK,
                           "--outbox",OUT] if False else
                          [sys.executable,"tools/check-receipt.py","--task",TASK,"--owner","chenzhengqi"],
                          capture_output=True,text=True,cwd="/home/cx/dptest")
BASE={"task_id":TASK,"ag":"chenzhengqi","status":"done",
      "deliverables":[{"path":"/tmp/x"}],"staged_rulings":[],"finished_ts":"2026-11-25T16:00:00+08:00"}
fails=0
def chk(n,ok,got=""):
    global fails
    print(("  PASS  " if ok else "  FAIL  ")+n+("" if ok else "  got=%r"%(got,)))
    if not ok: fails+=1

# T1 正常 list 形状
write(dict(BASE, acceptance_selfcheck=[{"item":"①","ok":True,"evidence":"真跑过"}]))
r=run()
chk("T1 正常 list 形状不被判红", "acceptance_selfcheck" not in r.stdout+r.stderr, (r.stdout+r.stderr)[:120])

# T2 dict 形状 ⇒ 必须判红（problems），不得 traceback
write(dict(BASE, acceptance_selfcheck={"①":"true","②":"true"}))
r=run()
out=r.stdout+r.stderr
chk("T2 dict 形状 ⇒ 判红且说清 schema，不崩",
    "AttributeError" not in out and "Traceback" not in out and "acceptance_selfcheck 形状错" in out, out[:200])

# T3 列表里混字符串 ⇒ 判红不崩
write(dict(BASE, acceptance_selfcheck=[{"item":"①","ok":True,"evidence":"x"},"我随手写的一句"]))
r=run()
out=r.stdout+r.stderr
chk("T3 列表混入字符串 ⇒ 判红不崩",
    "AttributeError" not in out and "Traceback" not in out and "不是对象" in out, out[:200])

# T4 顶层是字符串 ⇒ 判红不崩
write(dict(BASE, acceptance_selfcheck="all ok"))
r=run()
out=r.stdout+r.stderr
chk("T4 顶层字符串 ⇒ 判红不崩",
    "Traceback" not in out and "形状错" in out, out[:200])

# T5 对照：修前逻辑对 dict 必须崩（证明判据有区分力）
def old_logic(sc):
    try:
        return any(not x.get("ok") for x in sc)
    except AttributeError as e:
        return "AttributeError: %s" % e
o=old_logic({"①":"true"})
chk("T5 对照：修前逻辑对 dict 确实抛 AttributeError ⇒ 判据有区分力", "AttributeError" in str(o), o)

print(("\n 全部通过" if fails==0 else "\n %d 条失败"%fails))
sys.exit(1 if fails else 0)
