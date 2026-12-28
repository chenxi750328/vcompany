#!/usr/bin/env python3
"""TSK-DEL-0683 判据 A：门禁打印「✅ 门禁通过 A closed → in_progress」而台账未写入。

缺陷（VP 2026-11-28 实测）：task-gate.py 判的是"这次流转合不合规"，
  却用**已生效句式**报告，连跑 2 次台账末行仍是 closed（16 行全 closed）。
  即：**命令的报告与它的实际效果不一致**。

三阶自证：
  一阶 坏实现必红：修前那版（按 sha 钉死）结果里没有 wrote/status_after/fail_kind，
       且**写入器静默不写**时它照样 rc=0 且打印「✅ 门禁通过」。
  二阶 好实现必绿：写入器真写 ⇒ wrote=true / status_after=目标 / rc=0；
       写入器退出 1 或"退出 0 但没写" ⇒ rc=2 / fail_kind=gate_no_write / **不打印通过**。
  三阶 变异必红：把回读断言块删掉 ⇒ ②④ 必须翻红（判的是断言，不是文案）。
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(BASE, "tools", "task-gate.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def load(path, name):
    sp = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def seed(reg, status="closed"):
    open(reg, "w", encoding="utf-8").write(json.dumps(
        {"id": "TSK-DEL-0478", "category": "DEL", "status": status,
         "owner_seat": "chenzhengfei", "note": "夹具", "subject": "夹具", "title": "夹具",
         "agreements": []}, ensure_ascii=False) + "\n")


RUNNER = """import importlib.util, json, os, sys
GATE = os.environ["GATE_SRC"]
REG = os.environ["TASK_REGISTRY"]
rows = [json.loads(l) for l in open(REG, encoding="utf-8") if l.strip()]
before = rows[-1].get("status")
sp = importlib.util.spec_from_file_location("gate_under_test", GATE)
m = importlib.util.module_from_spec(sp)
sp.loader.exec_module(m)
# ★ 这里**故意**桩掉 check()：0683 判的是"报告与效果是否一致"，
#   C1/C2 判据本身的用例在 test-0477-seq-kind.py / _test-task-gate-edges.py 里，
#   不在这里重测（否则我要伪造一个真实会话信道才能让 check 通过，而那不是本卡的对象）。
m.check = lambda *a, **k: {"task_id": "TSK-DEL-0478", "ok": True, "code": 0,
                           "problems": [], "applied": {}, "from": before}
sys.argv = ["gate", "--task", "TSK-DEL-0478", "--to", "in_progress", "--registry", REG] + sys.argv[1:]
sys.exit(m.main())
"""


def run_gate(reg, *extra, gate=GATE, json_out=True):
    argv = [sys.executable, "-c", RUNNER] + list(extra) + (["--json"] if json_out else [])
    env = dict(os.environ, TASK_REGISTRY=reg, GATE_SRC=gate)
    return subprocess.run(argv, capture_output=True, text=True, env=env, timeout=300)


WRITER_OK = '''import json, sys
reg = sys.argv[sys.argv.index("--registry") + 1] if "--registry" in sys.argv else None
import os
reg = reg or os.environ["TASK_REGISTRY"]
rows = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()]
row = dict(rows[-1]); row["status"] = "in_progress"
open(reg, "a", encoding="utf-8").write(json.dumps(row, ensure_ascii=False) + "\\n")
print("stub: 已写入")
'''

WRITER_FAIL = '''import sys
print("stub: 拒绝写入", file=sys.stderr)
sys.exit(1)
'''

# 最坏的一种：退出 0、说自己成功，但一个字都没写（就是 0683 原缺陷的形状）
WRITER_SILENT = '''import sys
print(json.dumps({"success": True, "message": "已更新"})) if False else print("已更新")
sys.exit(0)
'''


def main():
    tmp = tempfile.mkdtemp(prefix="gate683-")
    reg = os.path.join(tmp, "reg.jsonl")
    w_ok = os.path.join(tmp, "w_ok.py")
    w_fail = os.path.join(tmp, "w_fail.py")
    w_silent = os.path.join(tmp, "w_silent.py")
    for p, body in ((w_ok, WRITER_OK), (w_fail, WRITER_FAIL), (w_silent, WRITER_SILENT)):
        open(p, "w", encoding="utf-8").write(body)

    src = open(GATE, encoding="utf-8").read()

    print("[① 一阶：修前那版必须被判红（它没有 wrote/status_after/fail_kind）]")
    # 修前版本按 sha 钉死取源码（不许用 HEAD：那是会动的坐标）
    old_sha = subprocess.run(["git", "-C", BASE, "log", "--format=%H", "-1", "--before",
                              "2026-11-28T18:30:00", "--", "tools/task-gate.py"],
                             capture_output=True, text=True).stdout.strip()
    old_src = subprocess.run(["git", "-C", BASE, "show", "%s:tools/task-gate.py" % old_sha],
                             capture_output=True, text=True).stdout
    ck("①-1 修前源码取到（按 sha %s，不是 HEAD）" % old_sha[:8], bool(old_src.strip()), old_sha)
    ck("①-2 修前源码里**没有** wrote / status_after / gate_no_write 三件套",
       ("status_after" not in old_src) and ("gate_no_write" not in old_src), "")
    ck("①-3 修前源码用的是已生效句式「✅ 门禁通过: …」",
       '("✅ 门禁通过" if res["ok"] else' in old_src
       or '"✅ 门禁通过" if res["ok"]' in old_src.replace("(", ""), "")
    # 真跑一遍修前版本（桩掉 check，只留它的**报告层**）：它必须打印"通过"，
    # 而结果里**没有任何写入凭据**（无 wrote/status_after），台账也没被动 —— 这就是缺陷现场。
    oldp = os.path.join(BASE, "tools", "_old-gate-0683.py")
    open(oldp, "w", encoding="utf-8").write(old_src)
    base_runner = """import importlib.util, json, os, sys
sp = importlib.util.spec_from_file_location("gate_old", os.environ["GATE_SRC"])
m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
m.check = lambda *a, **k: {"task_id": "TSK-DEL-0478", "ok": True, "code": 0,
                           "problems": [], "applied": {}, "from": "closed"}
sys.argv = ["gate", "--task", "TSK-DEL-0478", "--to", "in_progress", "--json"]
sys.exit(m.main())
"""
    real_reg = os.path.join(BASE, "data", "task-registry.jsonl")

    def _rows_of(tid):
        out = [json.loads(l) for l in open(real_reg, encoding="utf-8", errors="ignore")
               if l.strip() and json.loads(l).get("id") == tid]
        return out

    _n_before = len(_rows_of("TSK-DEL-0478"))
    rb = subprocess.run([sys.executable, "-c", base_runner], capture_output=True, text=True,
                        env=dict(os.environ, GATE_SRC=oldp), timeout=300)
    _n_after = len(_rows_of("TSK-DEL-0478"))
    try:
        jb = json.loads(rb.stdout)
    except Exception:
        jb = {}
    ck("①-4 修前版本打印「✅ 门禁通过: TSK-DEL-0478 closed → in_progress」（已生效句式）",
       rb.returncode == 0 and jb.get("ok") is True, (rb.returncode, rb.stdout[:150], rb.stderr[-200:]))
    ck("①-5 但它的结果里**没有** wrote（无从判断是不是它写的）且台账一行没多",
       ("wrote" not in jb) and _n_after == _n_before, ("wrote" in jb, _n_before, _n_after))
    try:
        os.unlink(oldp)
    except OSError:
        pass

    print("\n[② 二阶：写入器真写 ⇒ wrote=true / status_after=目标 / rc=0]")
    seed(reg)
    r = run_gate(reg, "--apply", "--writer", w_ok)
    j = json.loads(r.stdout)
    ck("②-1 rc=0 且 ok=true", r.returncode == 0 and j.get("ok") is True, (r.returncode, j.get("problems")))
    ck("②-2 wrote=true", j.get("wrote") is True, j.get("wrote"))
    ck("②-3 status_before=closed / status_after=in_progress（回读文件，不是写函数返回值）",
       j.get("status_before") == "closed" and j.get("status_after") == "in_progress",
       (j.get("status_before"), j.get("status_after")))
    ck("②-4 台账文件里末行确实变成 in_progress（第三方读，不信它自报）",
       [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()][-1]["status"] == "in_progress", "")

    print("\n[③ 反例：写入器退出 1 ⇒ rc=2 / gate_no_write / 不打印通过]")
    seed(reg)
    r = run_gate(reg, "--apply", "--writer", w_fail, json_out=False)
    rj = run_gate(reg, "--apply", "--writer", w_fail)
    jj = json.loads(rj.stdout)
    ck("③-1 非 JSON 输出 rc=2", r.returncode == 2, (r.returncode, r.stdout[:200]))
    ck("③-2 输出里**不含**「门禁通过」", "门禁通过" not in r.stdout, r.stdout[:150])
    ck("③-3 JSON 里 fail_kind=gate_no_write、ok=false、wrote=false",
       jj.get("fail_kind") == "gate_no_write" and jj.get("ok") is False and jj.get("wrote") is False,
       {k: jj.get(k) for k in ("fail_kind", "ok", "wrote")})
    ck("③-4 台账没被改（仍是 closed）",
       [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()][-1]["status"] == "closed", "")

    print("\n[④ 最坏的一种：写入器 exit 0 但没写（0683 原缺陷形状）⇒ 必须 rc=2]")
    seed(reg)
    r = run_gate(reg, "--apply", "--writer", w_silent)
    j = json.loads(r.stdout)
    ck("④-1 rc=2、ok=false、fail_kind=gate_no_write",
       r.returncode == 2 and j.get("ok") is False and j.get("fail_kind") == "gate_no_write",
       (r.returncode, j.get("ok"), j.get("fail_kind")))
    ck("④-2 status_after 仍是 closed（回读抓到了没写这件事）",
       j.get("status_after") == "closed", j.get("status_after"))

    print("\n[⑤ 不带 --apply：文案必须说未写入，不许用已生效句式]")
    seed(reg)
    r = run_gate(reg, json_out=False)
    jj = json.loads(run_gate(reg).stdout)
    ck("⑤-1 非 JSON 输出含「未写入」", "未写入" in r.stdout, r.stdout[:150])
    ck("⑤-2 非 JSON 输出不含「门禁通过」", "门禁通过" not in r.stdout, r.stdout[:150])
    ck("⑤-3 JSON 里 wrote=false 且带 status_after 字段",
       jj.get("wrote") is False and "status_after" in jj, {k: jj.get(k) for k in ("wrote", "status_after")})

    print("\n[⑥ 三阶变异：把回读断言删掉 ⇒ ④ 必须翻红]")
    mut = src.replace('''    if res["ok"] and a.apply and status_after != a.to:''',
                      '''    if False:  # 变异：回读断言被删''', 1)
    ck("⑥-1 变异确实改到断言块", mut != src, "")
    # 变异件必须放在 tools/ 下：它 import 同目录模块（ruling_signature 等），放 /tmp 会 ModuleNotFoundError
    mp = os.path.join(BASE, "tools", "_mut-gate-0683.py")
    open(mp, "w", encoding="utf-8").write(mut)
    seed(reg)
    rm = run_gate(reg, "--apply", "--writer", w_silent, gate=mp)
    try:
        jm = json.loads(rm.stdout)
    except Exception:
        print("     [debug] 变异版 rc=%s stderr=%s" % (rm.returncode, rm.stderr[-400:]))
        jm = {}
    ck("⑥-2 变异后同一个用例变成 rc=0 / ok=true（= ②④ 判的是断言行为，不是文案）",
       rm.returncode == 0 and jm.get("ok") is True and not jm.get("fail_kind"),
       (rm.returncode, jm.get("ok"), jm.get("fail_kind")))

    try:
        os.unlink(mp)
    except OSError:
        pass
    print("\nTSK-DEL-0683（门禁回读）判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
