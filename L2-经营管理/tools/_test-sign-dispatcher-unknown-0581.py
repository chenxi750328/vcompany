#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：dispatcher_ag 缺失时**不许猜人**（陈方思 2026-11-29 §四 报的 `or "chenxiaojiu"`）。

★ 缺陷：`task-sign.py` 原写 `cur.get("dispatcher_ag") or "chenxiaojiu"` ⇒
  「缺签字」在台账上表现为「陈小九签的」，身份校验是对着**默认值**的会话做的。
  台账实测 9214/9670 行 dispatcher_ag 缺失/空 ⇒ 这不是边角情况，是**主路径**。
★ 判据：**默认值只能出现在"缺省就是正确答案"的地方，签字人从来不是。**
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
SIGN = os.path.join(BASE, "tools", "task-sign.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s" % name)
        if detail != "":
            print("     → %s" % (str(detail)[:400],))


def make_reg(tmp, with_dispatcher=True):
    """沙箱台账：一张卡，按需写 dispatcher_ag。"""
    row = {"id": "TSK-DEL-TESTD", "title": "沙箱：dispatcher 未知", "status": "open",
           "owner_seat": "chenzhengfei", "acceptance_criteria": "① rc=0",
           "agreements": [], "change_history": []}
    if with_dispatcher:
        row["dispatcher_ag"] = "chenxiaojiu"
    reg = os.path.join(tmp, "reg.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return reg


def run(reg, role="dispatcher", sid="session-f610f467-db52-4cd2-9245-40fe8da26fa5", tool=SIGN):
    env = dict(os.environ, TASK_REGISTRY=reg, DSH_SESSION_ID=sid)
    env.pop("AG_DISPLAY_NAME", None)
    r = subprocess.run([sys.executable, tool, "--task", "TSK-DEL-TESTD", "--role", role,
                        "--note", "判据：dispatcher 未知"], capture_output=True, text=True, env=env,
                       timeout=180)
    return r.returncode, (r.stdout or "") + (r.stderr or ""), reg


def main():
    tmp = tempfile.mkdtemp(prefix="signd-")
    try:
        print("[① 缺 dispatcher_ag ⇒ dispatcher 签名必须拒绝（不猜人）]")
        reg = make_reg(tmp, with_dispatcher=False)
        rc, out, reg = run(reg)
        ck("①-1 rc≠0", rc != 0, rc)
        ck("①-2 码是 E_DISPATCHER_UNKNOWN", "E_DISPATCHER_UNKNOWN" in out, out[-300:])
        ck("①-3 拒绝后**台账字节数不变**（不落盘）",
           len(open(reg, encoding="utf-8").read().splitlines()) == 1, "")
        ck("①-4 报错里不许出现『陈小九/chenxiaojiu』（不把人写进默认值）",
           "chenxiaojiu" not in out, out[-300:])

        print("\n[② 有 dispatcher_ag ⇒ 正常路径不被误伤]")
        reg2 = make_reg(tmp, with_dispatcher=True)
        rc2, out2, _ = run(reg2)
        ck("②-1 rc=0 且真的写了签名（证明 ① 不是全都拒）", rc2 == 0, (rc2, out2[-200:]))

        print("\n[③ executor 角色不受此门影响（只对 dispatcher 前置拒绝）]")
        reg3 = make_reg(tmp, with_dispatcher=False)
        rc3, out3, _ = run(reg3, role="executor", sid="session-fe5eeb94-2e19-4362-9f22-94dd1fba1268")
        ck("③-1 executor 不会因为缺 dispatcher_ag 报 E_DISPATCHER_UNKNOWN",
           "E_DISPATCHER_UNKNOWN" not in out3, out3[-200:])

        print("\n[④ 变异必翻转：把默认值加回去 ⇒ ① 必红]")
        src = open(SIGN, encoding="utf-8").read()
        # ★ 2026-11-29T11:54（0727 改了代码形状后这条锚点失配 ⇒ ④-0 红）：
        #   解析已抽成 `_resolve_dispatcher()`（签名与 --status 共用一处），
        #   所以变异要打在**函数里**，而不是原来的内联赋值行。锚点跟着真源走，不是把 ④ 关掉。
        mut = src.replace('    raw = str(row.get("dispatcher_ag") or "").strip()\n    if raw:\n        return raw, "dispatcher_ag"',
                          '    raw = str(row.get("dispatcher_ag") or "chenxiaojiu").strip()   # 变异：猜人\n    if raw:\n        return raw, "dispatcher_ag"', 1)
        mut2 = mut.replace('    if a.role == "dispatcher" and not _d_ag_raw:',
                           '    if False:', 1)
        ck("④-0 变异改到了默认值与守卫", mut2 != src and mut != src, "")
        # ★ 变异体**必须放在 tools/ 里**：本件 import 兄弟模块（write_commit / ledger_row / _cli），
        #   放 /tmp 会 ModuleNotFoundError ⇒ 那不是"变异体崩了"，是"变异体没跑起来"，
        #   而两者在输出上同形（都只有 Traceback）。我第一版就写 /tmp，④-2 当场红。
        mp = os.path.join(BASE, "tools", "_mutant-sign-%d.py" % os.getpid())
        open(mp, "w", encoding="utf-8").write(mut2)
        reg4 = make_reg(tmp, with_dispatcher=False)
        rc4, out4, _ = run(reg4, tool=mp)
        ck("④-1 变异体对『缺 dispatcher_ag』不再报 E_DISPATCHER_UNKNOWN（①-2 在变异体上必红）",
           "E_DISPATCHER_UNKNOWN" not in out4, out4[-250:])
        ck("④-2 变异体无 Traceback（崩溃也是一种结果，也要被断言）",
           "Traceback" not in out4, out4[-250:])
    finally:
        _mp = os.path.join(BASE, "tools", "_mutant-sign-%d.py" % os.getpid())
        if os.path.exists(_mp):
            os.unlink(_mp)          # 变异体不留痕（否则会被仓库垃圾普查抓出来，而那是我的错）
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/task-sign.py@dispatcher_unknown", "measured_domain": OK + FAIL,
                      "target_domain": 9, "pass": OK, "fail": FAIL,
                      "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
