#!/usr/bin/env python3
"""TSK-DEL-0975 两根拆分 · 三阶自证（坏例红 / 好例绿 / 负控）

对象：P0 六文件 tools/{task-sign,identity-gate,task-register,task-update}.py、
tools/ci.sh、reviews-site/serve.py（/home/cx/dptest 字面量 → 计算根 + 双根 env）。

一阶 坏例红：判据能抓改造前文件（git show <BASE_REF>:<file> 含字面量 > 0）——判据对坏实现有效。
二阶 好例绿：改造后六文件字面量=0 + 语法过 + 本机真台账默认行为不变（identity-gate rc=0、三工具 --help rc=0）。
三阶 负控：①fixture 负控（判据不恒零）②VCOMPANY_LEDGER_ROOT 指空目录 ⇒ 工具显式红且错误指向假根
   （证明 env 真改路由、不静默回落真台账）③假台账放假任务行 ⇒ task-sign 越过 E_TASK_NOT_FOUND
   门走到 load_intent，错误不得指向 <假根>/tools/task-intent.py（证明软件模块在软件根解析，
   不在台账根；防负控②在 open(REG) 处空转红、根本没测到 load_intent 路由）。
   serve.py 的端到端路由（AC②）在克隆 fixture 里证（本脚本不起服务，避免动 task-board.json 缓存）。

BASE_REF 默认 HEAD；提交后复跑须传改造前基线（本任务=5ad72afd7）。
用法：python3 tools/_test-0975-two-root.py [BASE_REF]
退出码：0 全绿 / 1 有红
"""
import ast
import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIT = "/home/cx/dptest"  # 判据搜索模式：本文件是判据件，按 P0 清单豁免字面量
FILES = [
    "tools/task-sign.py",
    "tools/identity-gate.py",
    "tools/task-register.py",
    "tools/task-update.py",
    "tools/ci.sh",
    "reviews-site/serve.py",
]
# 缺省用改造前基线 5ad72afd7。提交之后 HEAD 已是修后文件，
# 再用 HEAD 当坏例，一阶「改造前字面量>0 / task-intent 拼在 ROOT」会失去靶子。
BASE_REF = sys.argv[1] if len(sys.argv) > 1 else "5ad72afd7"
results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(("✅" if ok else "❌") + " " + name + (("｜" + detail) if detail else ""))


# ── 一阶 坏例红：判据抓改造前文件 ──────────────────────────────
for f in FILES:
    r = subprocess.run(["git", "-C", REPO, "show", "%s:%s" % (BASE_REF, f)],
                       capture_output=True, text=True)
    n = r.stdout.count(LIT) if r.returncode == 0 else -1
    check("一阶坏例红 %s 改造前字面量>0" % f, r.returncode == 0 and n > 0,
          "BASE_REF=%s 字面量数=%d" % (BASE_REF, n))

# ── 一阶坏例红（负控③专用靶点）：改造前 task-sign 确实把 task-intent 拼在 ROOT（台账根）下 ──
# 没有这条，负控③的「错误不得指向 <假根>/task-intent」就是无靶断言；有了这条，
# 证明坏实现真会产生该错误 ⇒ 负控③对坏实现会红（判据有效性闭环）。
_r = subprocess.run(["git", "-C", REPO, "show", "%s:tools/task-sign.py" % BASE_REF],
                    capture_output=True, text=True)
_bad_pat = 'os.path.join(ROOT, "tools", "task-intent.py")'
check("一阶坏例红 task-sign 改造前把 task-intent 拼在 ROOT 下",
      _r.returncode == 0 and _bad_pat in _r.stdout,
      "BASE_REF=%s 命中=%s" % (BASE_REF, _bad_pat in _r.stdout))

# ── 三阶负控①：fixture 负控（判据不恒零）──────────────────────
with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tf:
    tf.write('P = "%s/reports/x.jsonl"\n' % LIT)
    fx = tf.name
try:
    n = open(fx, encoding="utf-8").read().count(LIT)
    check("三阶负控① fixture 字面量被同一判据抓到", n > 0, "fixture 计数=%d" % n)
finally:
    os.unlink(fx)

# ── 二阶 好例绿：改造后字面量=0 + 语法 ─────────────────────────
# 口径（CTO 2026-12-14 20:28 收窄 chat-20261214-202831-d173ef）：台账默认根回退到脚本所在检出
# （同树期检出即台账数据所在），**不把绝对路径写回文件** ⇒ 六文件字面量全部=0，白名单取消。
# 结构断言：task-sign 默认根必须是 env（TASK_SIGN_ROOT/VCOMPANY_LEDGER_ROOT）→ _CHECKOUT_ROOT
# （__file__ 派生）的回退链；且全文不得再出现 _SW_ROOT 这个名字。
for f in FILES:
    cur = open(os.path.join(REPO, f), encoding="utf-8").read()
    n = cur.count(LIT)
    check("二阶好例绿 %s 字面量=0" % f, n == 0, "当前字面量数=%d" % n)
    if f.endswith(".py"):
        try:
            ast.parse(cur)
            check("二阶语法 %s ast.parse" % f, True)
        except SyntaxError as e:
            check("二阶语法 %s ast.parse" % f, False, str(e))
_ts = open(os.path.join(REPO, "tools/task-sign.py"), encoding="utf-8").read()
check("二阶好例绿 task-sign 默认根=env→_CHECKOUT_ROOT 回退链",
      'ROOT = os.environ.get("TASK_SIGN_ROOT") or os.environ.get("VCOMPANY_LEDGER_ROOT") or _CHECKOUT_ROOT' in _ts)
check("二阶好例绿 task-sign _CHECKOUT_ROOT 由 __file__ 派生",
      '_CHECKOUT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))' in _ts)
check("二阶好例绿 task-sign 不再出现 _SW_ROOT 名字", "_SW_ROOT" not in _ts)
rc = subprocess.run(["bash", "-n", os.path.join(REPO, "tools/ci.sh")]).returncode
check("二阶 bash -n tools/ci.sh", rc == 0)

# ── 二阶 好例绿：本机真台账默认行为不变 ─────────────────────────
r = subprocess.run([sys.executable, os.path.join(REPO, "tools/identity-gate.py")],
                   capture_output=True, text=True)
check("二阶 identity-gate 默认 rc=0", r.returncode == 0, "rc=%d" % r.returncode)
check("二阶 identity-gate 身份含 chenfangjin", "chenfangjin" in r.stdout,
      "stdout 前 60 字=" + r.stdout[:60].replace("\n", " "))
for t in ("task-sign", "task-register", "task-update"):
    r = subprocess.run([sys.executable, os.path.join(REPO, "tools/%s.py" % t), "--help"],
                       capture_output=True)
    check("二阶 %s --help rc=0" % t, r.returncode == 0)

# ── 三阶负控②：假台账根 ⇒ 显式红，不静默回落真台账 ─────────────
with tempfile.TemporaryDirectory(prefix="fake-ledger-0975-") as td:
    r = subprocess.run([sys.executable, os.path.join(REPO, "tools/identity-gate.py")],
                       capture_output=True, text=True,
                       env={**os.environ, "VCOMPANY_LEDGER_ROOT": td})
    _err = (r.stderr or "") + (r.stdout or "")
    check("三阶负控② identity-gate 假根⇒红", r.returncode != 0,
          "rc=%d（默认对照 rc=0）" % r.returncode)
    # TSK-DEL-0975（CTO chat-20261214-213553-8f932d）：只断 rc!=0 不够——会话号缺失会走
    # 「没取到会话号 rc=2」早退，根本没打开 clones.json，红是空转的。补一条：红必须指向假根，
    # 证明失败发生在台账根下的 clones.json 读取（真测到路由），而非会话检查早退。
    # 本判据件由执行者登记会话跑（继承 DSH_SESSION_ID），与二阶 chenfangjin 断言同前提。
    check("三阶负控② identity-gate 错误指向假根（非会话号缺失早退）", td in _err,
          "错误含假根路径=%s；rc=%d" % (td in _err, r.returncode))

    r = subprocess.run([sys.executable, os.path.join(REPO, "tools/task-sign.py"),
                        "--task", "TSK-FAKE-0975", "--role", "executor"],
                       capture_output=True, text=True,
                       env={**os.environ, "VCOMPANY_LEDGER_ROOT": td})
    err = (r.stderr or "") + (r.stdout or "")
    check("三阶负控② task-sign 假根⇒红", r.returncode != 0, "rc=%d" % r.returncode)
    check("三阶负控② task-sign 错误指向假根（非静默回落）", td in err,
          "错误含假根路径=%s" % (td in err))

    # ── 三阶负控③：load_intent 真被测到（修 L422 的专用对照，防负控②空转红）──────────
    # 负控② 用空假根：红停在 open(REG)（台账里没文件），load_intent 根本没执行 ⇒ 对
    # 「task-intent 路由在软件根还是台账根」零证明力。本对照在假台账放一行 TSK-FAKE-0975，
    # 越过 E_TASK_NOT_FOUND 门进入 load_intent：
    #   · 修前形态（ROOT 拼 task-intent.py）⇒ 错误指向 <假根>/tools/task-intent.py ⇒ 红
    #   · 修后（_CHECKOUT_ROOT 解析）⇒ 模块在软件根找到，后续在假行上 fail-closed ⇒ 红但错误不含假 task-intent 路径
    os.makedirs(os.path.join(td, "data"), exist_ok=True)
    with open(os.path.join(td, "data", "task-registry.jsonl"), "w", encoding="utf-8") as f:
        f.write('{"id": "TSK-FAKE-0975", "title": "0975 负控假任务", "status": "in_progress",'
                ' "owner_seat": "chenfangjin"}\n')
    r = subprocess.run([sys.executable, os.path.join(REPO, "tools/task-sign.py"),
                        "--task", "TSK-FAKE-0975", "--role", "executor"],
                       capture_output=True, text=True,
                       env={**os.environ, "VCOMPANY_LEDGER_ROOT": td,
                            "DSH_SESSION_ID": "session-cb095707-2987-4933-a6a7-d885fa3c39d1"})
    err = (r.stderr or "") + (r.stdout or "")
    _tail = err.strip().splitlines()[-1][:100] if err.strip() else "(无输出)"
    check("三阶负控③ task-sign 越过 E_TASK_NOT_FOUND 门（对照不空转）",
          "E_TASK_NOT_FOUND" not in err, "错误尾=" + _tail)
    _bad_path = os.path.join(td, "tools", "task-intent.py")
    check("三阶负控③ task-sign 不在假根下解析 task-intent（软件模块走软件根）",
          r.returncode != 0 and _bad_path not in err,
          "rc=%d；错误含假根 task-intent 路径=%s" % (r.returncode, _bad_path in err))

fails = [x for x in results if not x[1]]
print("\n结果: %d 过 / %d 败" % (len(results) - len(fails), len(fails)))
if fails:
    for name, _, detail in fails:
        print("  败: %s %s" % (name, detail))
sys.exit(1 if fails else 0)