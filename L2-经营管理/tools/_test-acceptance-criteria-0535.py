import json, os, subprocess, sys, tempfile
TMP=tempfile.mkdtemp(prefix="tac-"); REG=os.path.join(TMP,"r.jsonl")
BASE={"id":"TSK-DEL-TAC","status":"open","owner_seat":"chenxiaojiu","category":"DEL",
      "acceptance_criteria":"老写法：一整条字符串"}
open(REG,"w",encoding="utf-8").write(json.dumps(BASE,ensure_ascii=False)+"\n")
def run(*a):
    e=dict(os.environ); e["TASK_REGISTRY"]=REG
    return subprocess.run([sys.executable,"tools/task-update.py","--id","TSK-DEL-TAC"]+list(a),
                          capture_output=True,text=True,env=e,cwd="/home/cx/dptest")
def ac():
    d=None
    for l in open(REG,encoding="utf-8"):
        l=l.strip()
        if l: d=json.loads(l)
    return d.get("acceptance_criteria")
fails=0
def chk(n,ok,got=""):
    global fails
    print(("  PASS  " if ok else "  FAIL  ")+n+("" if ok else "  got=%s"%(got,)))
    if not ok: fails+=1

# T1 不传 ⇒ 原字符串不动（向后兼容）
r=run("--note","x")
chk("T1 不传则保持原字符串（兼容）", r.returncode==0 and isinstance(ac(),str), ac())

# ★ 2026-11-27 口径变更（TSK-DEL-0616 字段类型契约，陈方瑟复核）：
#   acceptance_criteria = **str**（整段文本），test_cases = list[str]。
#   本脚本 2026-11-25 写的 T2/T3 断言「AC 落成 list」与现行契约冲突，已按契约改写：
#   仍验「三条按序、单条也留、空串被过滤」，但形状判据是 str + 换行分隔。
# T2 传三条 ⇒ 仍 str，三行按序
r=run("--acceptance-criteria","① 连跑两次 EXIT=0","--acceptance-criteria","② 四条断言全绿","--acceptance-criteria","③ 时钟可冻结")
chk("T2 传三条 ⇒ 仍是 str 且三行按序",
    r.returncode==0 and ac()=="老写法：一整条字符串\n① 连跑两次 EXIT=0\n② 四条断言全绿\n③ 时钟可冻结", ac())

# T3 传一条 ⇒ 仍 str（不是 list）
r=run("--acceptance-criteria","唯一一条")
chk("T3 传一条也保持 str（AC 是整段文本字段）",
    r.returncode==0 and isinstance(ac(),str) and ac().endswith("唯一一条"), ac())

# T4 空串过滤（空条目不得写成空行）
r=run("--acceptance-criteria","  ","--acceptance-criteria","真条目")
chk("T4 空串被过滤，只剩真条目", r.returncode==0 and ac().strip().endswith("真条目") and "\n\n" not in ac(), ac())

# T5 二阶自证（不在本脚本内做，手动执行，2026-11-25 16:2x 实测）：
#   把本文件的写入分支改成 `if getattr(...): pass` ⇒ T1-T4 中 T2/T3/T4 全红（4 条失败）
#   还原后 ⇒ EXIT=0。
#   所以 T2/T3/T4 不是"跑得过"，是"挖掉实现会红"。
#   ★ 2026-11-27（陈方瑟 16:09 指正）：上面这句「必须原地改再还原」已过期，且**有害** ——
#     它会让下一个人为了自证去原地改 tools/task-update.py（本项目最高频写入口）。
#     这个理由当时不成立：拷到 /tmp 崩是因为没把同目录模块一起带过去，不是因为不能拷。
#
#   安全变异做法（已实测，2026-11-27 16:10）：
#     ① mkdir -p /tmp/mut/tools && cp -a tools/*.py /tmp/mut/tools/
#     ② 在副本里改（sed 或 python 皆可），**生产文件一个字节都不动**
#     ③ sys.path.insert(0, "/tmp/mut/tools") 后 importlib 从副本加载被测模块
#     —— 实测副本里 import 正常、变异可观测（early return 失效 ⇒ 内层 1.01s → TimeoutError ⇒ 判据红）
#   另一条等价路线：importlib 正常加载生产模块 + monkeypatch 目标函数（不动文件，只在该进程内改）。
#   两种都不需要碰 tools/task-update.py。

print(("\n 全部通过" if fails==0 else "\n %d 条失败"%fails))
sys.exit(1 if fails else 0)
