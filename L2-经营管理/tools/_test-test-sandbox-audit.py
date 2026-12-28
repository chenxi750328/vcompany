#!/usr/bin/env python3
"""判据件：test-sandbox-audit.py —— 必须能区分"引用生产路径"与"写生产路径"（否则假红比漏报更坏）。

三阶：
 一阶 只读引用 ⇒ amber（不是 red）
 二阶 写模式 open 到生产台账 ⇒ red
 三阶 写完但用 TASK_REGISTRY 覆盖 ⇒ amber（沙箱合规，但要看一眼是不是每条写路径都覆盖了）
"""

# 强度：structure —— 对扫描器做三组夹具；未对全部 212 个判据件实跑扫描（陈方弦 §9.362 ④：弱判据不许被引用为强判据）
STRENGTH = "structure"
import importlib.util
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sp = importlib.util.spec_from_file_location("tsa", os.path.join(ROOT, "tools", "test-sandbox-audit.py"))
m = importlib.util.module_from_spec(sp)
sp.loader.exec_module(m)

OK = NG = 0


def ck(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        NG += 1
        print("  ❌ %s %s" % (name, str(detail)[:200]))


def mk(body):
    d = tempfile.mkdtemp(prefix="tsa-")
    p = os.path.join(d, "_test-x.py")
    open(p, "w", encoding="utf-8").write(body)
    return p


print("一阶 只读引用 ⇒ 不判 red")
hits, covers, wr = m.scan(mk('rows=[json.loads(l) for l in open("data/task-registry.jsonl")]\n'))
ck("命中生产路径但不判写", hits != [] and wr is False, (hits, wr))

print("二阶 写模式 open 到生产台账 ⇒ red")
hits2, _, wr2 = m.scan(mk('import os\nROOT="/x"\np=os.path.join(ROOT,"data","task-registry.jsonl")\n'
                          'f=open(p,"a")\nf.write("x")\nf.close()\n'))
ck("识别为写", wr2 is True, (hits2, wr2))

print("三阶 有 TASK_REGISTRY 覆盖 ⇒ 覆盖手段可见（walk 不到 red 也要求有覆盖证据）")
hits3, cov3, wr3 = m.scan(mk('import os\np=os.environ["TASK_REGISTRY"]\n'
                             'f=open(p,"w")\nf.write("x")\n'))
ck("覆盖手段被识别", "TASK_REGISTRY" in cov3, cov3)

print("四阶 口径声明必须进输出（陈方弦 §四：不然 red=0 会被读成『生产写全部查过』）")
import subprocess as _sp, sys as _sys
_r = _sp.run([_sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "test-sandbox-audit.py")],
             capture_output=True, text=True, timeout=120)
ck("④-1 头部含『本次口径』", "本次口径" in _r.stdout, _r.stdout[:80])
ck("④-2 头部明说第二层间接不判", "第二层间接" in _r.stdout, _r.stdout[:80])
ck("④-3 头部带 ts", "ts=" in _r.stdout, _r.stdout.splitlines()[1][:60] if len(_r.stdout.splitlines()) > 1 else "")

print("\n强度=structure（对扫描器做三组夹具；未对全部 212 个判据件实跑扫描）")
print("判据：✅ %d ❌ %d" % (OK, NG))
sys.exit(0 if NG == 0 else 1)
