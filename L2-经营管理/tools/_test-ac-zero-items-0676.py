#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0676 判据：`--set-ac` 的值「非空但解析出 0 条」必须拒写。

缺陷来处（我自己的事故，2026-11-28 14:00）：
  TSK-DEL-0660 连做两次 `--set-ac` 之后 `acceptance_criteria` 解析出 **0 条**，
  命令 rc=0、输出只说「条数 3→0」，我当成"改好了"就往下走 ⇒
  一张没有验收标准的卡 + VP 11-27 的 dispatcher 签名一起作废。

原守卫为什么没拦住：它判的是 `str.strip()` 为空（`--set-ac "  "`），
而 `";"`、`" ; "` 这类**非空但按换行/分号切分后一条不剩**的值，strip 不为空 ⇒ 一路写进去。

判据要点（三阶）：
  ① 修前基线必红：`git show <基线sha>:tools/task-amend.py` 跑 `--set-ac ";"` ⇒ 真的写进去、AC 解析 0 条
     （并且基线自检：该版源码里没有 E_AC_NO_ITEMS —— 证明"修的是这个"）
  ② 修后必绿：同一输入 ⇒ rc=64(EX_USAGE/caller) + E_AC_NO_ITEMS + 台账 0 行
     ★ 2026-11-29T18:0x criterion_changed：rc 20→64（20 在码表是 DUPLICATE/handled_by=none ⇒ 会把"你写错了"报成"不用管"）
  ③ 真故障仍红 / 合法不回归：正常 AC 照写；空串仍走原守卫（两道守卫不许互相顶替）
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
SUT = os.path.join(BASE, "tools", "task-amend.py")
BASE_SHA = os.environ.get("AC_GUARD_BASELINE_SHA", "d69605a0")   # 修前 sha（打这个洞时的 HEAD）
PY = sys.executable
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:400]))


def mkreg(tmpd, ac="① 原有验收标准一\n② 原有验收标准二"):
    reg = os.path.join(tmpd, "task-registry.jsonl")
    row = {"id": "TSK-DEL-9001", "category": "DEL", "status": "open",
           "title": "判据件沙箱卡", "owner_seat": "chenzhengfei", "dispatcher": "chenxiaojiu",
           "created_ts": "2026-11-28T10:00:00+08:00",
           "acceptance_criteria": ac, "test_cases": ["T1 沙箱用例"], "agreements": []}
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return reg


def run(sut, reg, ac, extra=None):
    cmd = [PY, sut, "--id", "TSK-DEL-9001", "--set-ac", ac,
           "--ac-reason", "判据件沙箱变更", "--by-session", "session-fe5eeb94-2e19-4362-9f22-94dd1fba1268"]
    env = dict(os.environ, TASK_REGISTRY=reg)
    return subprocess.run(cmd + (extra or []), cwd=BASE, env=env,
                          capture_output=True, text=True, timeout=180)


def lastrow(reg):
    rows = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()]
    return rows[-1], len(rows)


def ac_items(row):
    sys.path.insert(0, os.path.join(BASE, "tools"))
    import _ledger_fields as lf
    return lf.as_list(row.get("acceptance_criteria"))


def main():
    global OK, FAIL
    tmpd = tempfile.mkdtemp(prefix="t0676-")
    print("TSK-DEL-0676 判据 · 沙箱 %s · 修前基线 %s" % (tmpd, BASE_SHA))
    try:
        # ★ 基线必须放在 tools/ 里跑：它 `import` 同级模块（task-intent.py 等），
        #   放到 /tmp 会 FileNotFoundError —— 这不是"判据不许"，是"负控要走在被测代码真会走的路径上"。
        baseline = os.path.join(BASE, "tools", "_baseline-amend-0676-tmp.py")
        src = subprocess.run(["git", "show", "%s:tools/task-amend.py" % BASE_SHA],
                             cwd=BASE, capture_output=True, text=True)
        if src.returncode != 0 or not src.stdout:
            print("  ❌ 取不到修前基线 %s（按红处理，不许「取不到就不作判」）" % BASE_SHA)
            FAIL += 1
            raise SystemExit(1)
        open(baseline, "w", encoding="utf-8").write(src.stdout)

        # ---------- ① 修前基线：缺陷必须能复现 ----------
        ck("①-0 基线自检：修前源码里没有 E_AC_NO_ITEMS（证明这道守卫是这次才有的）",
           "E_AC_NO_ITEMS" not in src.stdout, "")
        reg1 = mkreg(tmpd + "/b1" if False else (os.makedirs(os.path.join(tmpd, "b1"), exist_ok=True) or os.path.join(tmpd, "b1")))
        r1 = run(baseline, reg1, ";")
        row1, n1 = lastrow(reg1)
        items1 = ac_items(row1)
        ck("①-1 修前基线 rc=0（照收）", r1.returncode == 0, "rc=%d %s" % (r1.returncode, (r1.stdout + r1.stderr)[-200:]))
        ck("①-2 修前基线真的写进去了（台账行数 +1）", n1 == 2, "行数=%d" % n1)
        ck("①-3 修前基线的 AC 解析出 **0 条**（这就是事故现场：卡没有验收标准）", len(items1) == 0, items1)

        # ---------- ② 修后：同一输入必须拒写 ----------
        os.makedirs(os.path.join(tmpd, "f1"), exist_ok=True)
        reg2 = mkreg(os.path.join(tmpd, "f1"))
        r2 = run(SUT, reg2, ";")
        _row2, n2 = lastrow(reg2)
        out2 = r2.stdout + r2.stderr
        ck("②-1 修后 rc=64（caller 错，不是幂等不用管）", r2.returncode == 64, "rc=%d" % r2.returncode)
        ck("②-2 修后报 E_AC_NO_ITEMS", "E_AC_NO_ITEMS" in out2, out2[-200:])
        ck("②-3 修后台账 0 行写入", n2 == 1, "行数=%d" % n2)

        # ---------- ③ 合法值不回归 ----------
        os.makedirs(os.path.join(tmpd, "f2"), exist_ok=True)
        reg3 = mkreg(os.path.join(tmpd, "f2"))
        r3 = run(SUT, reg3, "① 新标准一\n② 新标准二\n③ 新标准三")
        row3, n3 = lastrow(reg3)
        ck("③-1 合法多行 AC 照写（rc=0，台账 +1）", r3.returncode == 0 and n3 == 2,
           "rc=%d 行数=%d" % (r3.returncode, n3))
        ck("③-2 写入后 AC 正好 3 条", len(ac_items(row3)) == 3, ac_items(row3))
        os.makedirs(os.path.join(tmpd, "f3"), exist_ok=True)
        reg4 = mkreg(os.path.join(tmpd, "f3"))
        r4 = run(SUT, reg4, "单条验收标准（含中文标点：顿号、括号（））")
        ck("③-3 单条 AC（含中文标点）照写", r4.returncode == 0 and len(ac_items(lastrow(reg4)[0])) == 1,
           (r4.stdout + r4.stderr)[-160:])

        # ---------- ④ 两道守卫不许互相顶替 ----------
        os.makedirs(os.path.join(tmpd, "f4"), exist_ok=True)
        reg5 = mkreg(os.path.join(tmpd, "f4"))
        r5 = run(SUT, reg5, "   ")
        out5 = r5.stdout + r5.stderr
        # ★ 原守卫没有 error code，报的是「--set-ac 为空 ⇒ 拒绝写」；
        #   断言要钉真实文案，并且必须确认**没有**走到新守卫（否则两道守卫被顶替了也看不出来）。
        ck("④-1 纯空白 ⇒ 走原守卫（报「为空」，且**不含** E_AC_NO_ITEMS）",
           r5.returncode == 64 and "为空" in out5 and "E_AC_NO_ITEMS" not in out5, out5[-200:])
        os.makedirs(os.path.join(tmpd, "f5"), exist_ok=True)
        reg6 = mkreg(os.path.join(tmpd, "f5"))
        r6 = run(SUT, reg6, ";;")
        out6 = r6.stdout + r6.stderr
        ck("④-2 全是分号 ⇒ 新守卫 E_AC_NO_ITEMS（不是 E_AC_EMPTY）",
           r6.returncode == 64 and "E_AC_NO_ITEMS" in out6 and "E_AC_EMPTY" not in out6, out6[-200:])

        # ---------- ⑤ JSON 数组提示（不拒写，但要喊） ----------
        os.makedirs(os.path.join(tmpd, "f6"), exist_ok=True)
        reg7 = mkreg(os.path.join(tmpd, "f6"))
        r7 = run(SUT, reg7, '["标准一","标准二"]')
        out7 = r7.stdout + r7.stderr
        ck("⑤-1 JSON 数组字符串 ⇒ 不拒写（rc=0）", r7.returncode == 0, "rc=%d" % r7.returncode)
        ck("⑤-2 但必须警告「换行分隔纯文本」", "换行分隔纯文本" in out7, out7[-200:])
    finally:
        _b = os.path.join(BASE, "tools", "_baseline-amend-0676-tmp.py")
        if os.path.exists(_b):
            os.remove(_b)
        shutil.rmtree(tmpd, ignore_errors=True)

    print("\nTSK-DEL-0676 判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
