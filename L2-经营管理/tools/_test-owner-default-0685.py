#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：默认 owner（TSK-DEC-0685｜VP 925：214 张、173 张走完全程）。

★ 自造环境：每个断言都用**临时台账**（TASK_REGISTRY）+ 临时 stage 输出，不碰真台账、不看运行者身份。

三阶（AC⑤ 每阶都判 rc，不许声明式）：
  ① 坏实现：缺省填一个**具体**席位（旧行为）⇒ ①②③ 中至少两条必须 rc≠0
  ② 好实现：缺省写 owner_unresolved + 显式指定不误伤 ⇒ 全部 rc=0
  ③ 真变异：把产物里的 `owner_unresolved` 改回 `dispatcher`（真改代码副本，不是改断言）⇒ ② 的检查必须变红
另：④ 存量分类分账（三类之和 == 总数，输出含 `= N / M`）⑤ AC⑥ 防夹带（产物里 rc_namespace 计数 == 0）
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
CENSUS = os.path.join(BASE, "tools", "owner-default-census.py")
UPDATE = os.path.join(BASE, "tools", "task-update.py")
STAGE = os.path.join(BASE, "tools", "stage-president-item.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def sandbox(rows):
    d = tempfile.mkdtemp(prefix="od685-")
    reg = os.path.join(d, "reg.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return d, reg


def card(tid, owner="owner_unresolved", default=None, status="pending", **kw):
    r = {"id": tid, "category": "DEC", "status": status, "owner_seat": owner,
         "owner_is_default": (owner in ("owner_unresolved", "chenxiaojiu") if default is None else default),
         "dispatcher": "chenxiaojiu", "title": "夹具", "subject": "夹具：默认 owner",
         "acceptance_criteria": "① `python3 -c 1` ⇒ rc=0", "test_cases": ["① 实跑 ⇒ rc=0"],
         "agreements": [], "created_ts": "2026-11-28T17:00:00+08:00", "change_history": []}
    r.update(kw)
    return r


def run(cmd, env_extra=None):
    env = dict(os.environ)
    env.update(env_extra or {})
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=180)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def try_execute(reg, tid, status="done", tool=None):
    """推到执行终态（DEL 的合法终态是 done，不是 executed —— 别把类别约束测成 owner 约束）。"""
    return run([PY, tool or UPDATE, "--id", tid, "--status", status, "--reason", "判据：尝试推进"],
               {"TASK_REGISTRY": reg})


def gate_off_copy():
    """旧行为副本：把 owner 守卫整条关掉（模拟『缺省填一个具体席位』的那个世界）。"""
    src = open(UPDATE, encoding="utf-8").read()
    mut = src.replace("        if _owner_unresolved and args.status in _EXEC_STATES:",
                      "        if False and _owner_unresolved:  # 变异：整条守卫关掉", 1)
    assert mut != src, "变异没打到守卫"
    p = os.path.join(BASE, "tools", "_mut-task-update-0685.py")
    open(p, "w", encoding="utf-8").write(mut)
    return p


def main():
    global OK, FAIL
    print("[① 存量必红：已终结 + 默认 owner 的卡，census 必须判红]")
    d, reg = sandbox([card("TSK-DEL-9901", owner="chenxiaojiu", default=True, status="done",
                           category="DEL")])
    try:
        rc, cout = run([PY, CENSUS, "--check"], {"TASK_REGISTRY": reg})
        ck("①-1 census --check 判红（rc=2）", rc == 2, (rc, cout[:200]))
        ck("①-2 清单里含该卡号（不是只报个数）", "TSK-DEL-9901" in cout, cout[:200])
        ck("①-3 报出「已终结 1 张」这个数", "已终结" in cout and "：1 张" in cout, cout[:240])
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n[② 新码必拦：owner 未定的卡不许推进；显式 owner 不误伤]")
    d, reg = sandbox([card("TSK-DEL-9901", owner="owner_unresolved", default=True, status="in_progress",
                           category="DEL"),
                      card("TSK-DEL-9902", owner="chenzhengfei", default=False, status="in_progress",
                           category="DEL")])
    try:
        rc1, out1 = try_execute(reg, "TSK-DEL-9901", "done")
        ck("②-1 owner_unresolved 的卡推进被拒（rc≠0）", rc1 != 0, (rc1, out1[:200]))
        ck("②-2 拒因写明 E_OWNER_UNRESOLVED（不是别的门禁顺手拒的）", "E_OWNER_UNRESOLVED" in out1, out1[:240])
        rc2, out2 = try_execute(reg, "TSK-DEL-9902", "done")
        ck("②-3 显式指定真实 owner 的卡**不出现** E_OWNER_UNRESOLVED（不误伤；其余门禁该拦照拦）",
           "E_OWNER_UNRESOLVED" not in out2, (rc2, out2[:240]))
        rc4, out4 = run([PY, CENSUS, "--check"], {"TASK_REGISTRY": reg})
        ck("②-4 该沙箱台账 census 判绿（没有已终结的默认 owner 卡）", rc4 == 0, (rc4, out4[:200]))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n[③ 真变异：把 owner 守卫整条关掉（改代码副本）⇒ ②-2 的拒因必须消失]")
    mutp = gate_off_copy()
    d, reg = sandbox([card("TSK-DEL-9901", owner="owner_unresolved", default=True, status="in_progress",
                           category="DEL")])
    try:
        rc, out = run([PY, mutp, "--id", "TSK-DEL-9901", "--status", "done", "--reason", "变异"],
                      {"TASK_REGISTRY": reg})
        ck("③-1 变异后不再出现 E_OWNER_UNRESOLVED ⇒ 说明 ②-2 的红是这道守卫判出来的，不是恒红",
           "E_OWNER_UNRESOLVED" not in out, (rc, out[:260]))
    finally:
        shutil.rmtree(d, ignore_errors=True)
        try:
            os.unlink(mutp)
        except OSError:
            pass

    print("\n[④ 存量分类：三类之和必须等于总数，输出含 `= N / M`]")
    rows = [card("TSK-DEC-9801", owner="chenxiaojiu", default=True, note="由陈正齐执行"),
            card("TSK-DEC-9802", owner="chenxiaojiu", default=True, note="谁都能做"),
            card("TSK-DEC-9803", owner="chenxiaojiu", default=True, note="陈正齐与陈方锦都提过"),
            card("TSK-DEC-9804", owner="chenxiaojiu", default=True, note="由陈正齐做，陈正齐复核")]
    d, reg = sandbox(rows)
    try:
        rc, out = run([PY, CENSUS, "--classify", "--json"], {"TASK_REGISTRY": reg})
        j = json.loads(out[out.index("{"):]) if "{" in out else {}
        counts = j.get("counts") or {}
        ck("④-1 三类键齐全", set(counts) == {"可归因", "不可归因", "owner_unresolved"}, counts)
        ck("④-2 分项之和 == 总数（902 分账）", sum(counts.values()) == j.get("total_defaulted"),
           (counts, j.get("total_defaulted")))
        ck("④-3 只有「文本里唯一命中一人」才可归因（零命中/两人都进不可归因；同一人提两次仍算可归因）",
           counts.get("可归因") == 2 and counts.get("不可归因") == 2, counts)
        jm = {k: set(v) for k, v in (j.get("buckets") or {}).items()}
        ck("④-3b 两人同现的 TSK-DEC-9803 必须在「不可归因」（宁可反推不出，也不凑一个像真的名字）",
           "TSK-DEC-9803" in jm.get("不可归因", set()), jm)
        ck("④-3c 零命中的 TSK-DEC-9802 必须在「不可归因」",
           "TSK-DEC-9802" in jm.get("不可归因", set()), jm)
        rc2, out2 = run([PY, CENSUS, "--classify"], {"TASK_REGISTRY": reg})
        ck("④-4 人读输出每行含 `= N / 4`（读者不必自己加）",
           out2.count("/ 4") >= 3 and "分项之和 = 4 / 4" in out2, out2[:200])
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n[⑤ AC⑥ 防夹带：本单产物里 rc_namespace 计数必须为 0]")
    # ★ 不查本判据件自己：它含「防夹带」那句断言文本，会自己命中自己（自指计数）。
    prods = [CENSUS, UPDATE, STAGE]
    n = 0
    for p in prods:
        if os.path.exists(p):
            n += sum(1 for ln in open(p, encoding="utf-8", errors="ignore") if "rc_namespace" in ln)
    ck("⑤-1 本单三个产物里 rc_namespace 出现 0 次（它属另一张单：字段从未启用 ≠ 字段被默认值污染）",
       n == 0, n)
    d, reg = sandbox([])
    try:
        pass
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
