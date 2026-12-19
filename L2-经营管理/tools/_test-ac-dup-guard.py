#!/usr/bin/env python3
"""判据：AC 追加不许造成「两版并存」（TSK-DEL-0679 现场）。

现场（2026-11-28 20:12）：`task-update --acceptance-criteria` 是**追加**语义，于是"把 AC 重写一遍再追加"
得到一张卡里两段 AC：旧的「回归七件…必须全绿」（不可满足）+ 新的「11 项绿或已立卡收口」。
读者自上而下先撞旧的那句 ⇒ **同一字段里两版并存，等于两句话都作废**。

判据（不猜语义）：**AC 归一后不许出现两条完全相同的非空行** —— 重复行在数据上就是"同一句话写了两遍"，
而它的成因几乎总是"想替换却用了追加"。
三阶：坏（重复追加）红 / 好（真新增一行）绿 / 变异（拆掉重复检测）⇒ 坏的重回绿 ⇒ ①② 必红。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TU = os.path.join(BASE, "tools", "task-update.py")
OK = FAIL = 0
PLANNED = 9
REG = os.path.join(BASE, "data", "task-registry.jsonl")


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:260]))


def _norm(x):
    return " ".join(str(x).replace("\r", "").split())


def run(reg, ac_items, tu=TU):
    env = dict(os.environ, TASK_REGISTRY=reg)
    cmd = [sys.executable, tu, "--id", "TSK-DEL-0679", "--reason", "判据夹具"]
    for it in ac_items:
        cmd += ["--acceptance-criteria", it]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=180)
    return r


def main():
    tmp = tempfile.mkdtemp(prefix="acdup-")
    reg = os.path.join(tmp, "task-registry.jsonl")
    try:
        # 夹具：一张已有 3 行 AC 的卡
        base_ac = "覆盖且内容不同 ⇒ 必须落 change_history\n回归七件（A/B/C）必须全绿\n遗留待办（本卡不关）：第二存放处"
        row = {"id": "TSK-DEL-0679", "title": "夹具", "status": "in_progress",
               "owner_seat": "chenzhengfei", "acceptance_criteria": base_ac}
        open(reg, "w", encoding="utf-8").write(json.dumps(row, ensure_ascii=False) + "\n")

        # ★ 关键：要模仿 0679 的真实形态 —— **整段重写后再追加**，其中一部分行与既有行相同、
        #   另一部分是"改写后的新结论"。整段**完全**相同会被 append_ac 判成"已在，跳过"（不是这次要测的病）。
        rewrite = "回归七件（A/B/C）必须全绿\n新增：跑完必须 11 项绿或已立卡收口"
        print("[① 坏：整段重写后再追加（旧结论行与新结论行并存） ⇒ 必须拒写]")
        r1 = run(reg, [rewrite])
        out1 = (r1.stdout or "") + (r1.stderr or "")
        ck("①-1 rc≠0（不是「写成功然后报个条数」）", r1.returncode != 0, r1.returncode)
        ck("①-2 打出 E_AC_DUP_LINES", "E_AC_DUP_LINES" in out1, out1[-220:])
        _after = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()][-1]
        ck("①-3 台账未被写坏（AC 原样，没有两版并存）",
           _norm(_after["acceptance_criteria"]) == _norm(base_ac), _after["acceptance_criteria"])

        print("\n[② 好：真新增一行（不重复） ⇒ 必须放行]")
        r2 = run(reg, ["新增一条：跑完必须 11 项绿或已立卡收口"])
        ck("②-1 rc=0", r2.returncode == 0, (r2.stdout or "") + (r2.stderr or ""))
        _after2 = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()][-1]
        ck("②-2 新行落进去了，且旧行还在（追加语义不变）",
           "11 项绿或已立卡收口" in _after2["acceptance_criteria"]
           and "回归七件（A/B/C）必须全绿" in _after2["acceptance_criteria"])

        print("\n[③ 变异：拆掉重复检测 ⇒ ① 必须重新变红（证明这条守卫真在判）]")
        src = open(TU, encoding="utf-8").read()
        mut = src.replace("        if _dups:", "        if False and _dups:", 1)
        ck("③-1 变异改到了守卫分支", mut != src, "未找到守卫")
        # ★ 变异体必须放在 tools/ 下：task-update.py 用 `import _ledger_fields`（同目录导入），
        #   放 /tmp 会 ModuleNotFoundError ⇒ 崩溃，而崩溃时也不出现 E_AC_DUP_LINES ⇒ **③-2 会假绿**。
        #   这是"排除比证明便宜"的反面教材：崩溃也要被当成一种结果来断言。
        mp = os.path.join(BASE, "tools", "_mut-task-update-acdup.py")
        open(mp, "w", encoding="utf-8").write(mut)
        open(reg, "w", encoding="utf-8").write(json.dumps(row, ensure_ascii=False) + "\n")
        r3 = run(reg, [rewrite], tu=mp)
        out3 = (r3.stdout or "") + (r3.stderr or "")
        ck("③-2a 变异体真跑起来了（没有 Traceback ⇒ 不是靠崩溃假绿）",
           "Traceback" not in out3, out3[-300:])
        ck("③-2b 变异后同一夹具不再被拒（E_AC_DUP_LINES 不再出现）", "E_AC_DUP_LINES" not in out3, out3[-200:])
        _after3 = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()][-1]
        ck("③-3 变异后台账真的出现两版并存（这才是这条守卫存在的原因）",
           _norm(_after3["acceptance_criteria"]).count(_norm("回归七件（A/B/C）必须全绿")) >= 2,
           _after3["acceptance_criteria"][:160])
    finally:
        try:
            os.unlink(os.path.join(BASE, "tools", "_mut-task-update-acdup.py"))
        except OSError:
            pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n判据：✅%d ❌%d（计划 %d）" % (OK, FAIL, PLANNED))
    import datetime
    print(json.dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/task-update.py --acceptance-criteria 守卫",
                      "measured_domain": OK + FAIL, "target_domain": PLANNED,
                      "pass": OK, "fail": FAIL, "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
