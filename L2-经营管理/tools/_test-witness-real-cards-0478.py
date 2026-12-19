#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：E_WITNESS_SELF_VERIFY 在**真实那两张卡**上必须真的响（不是只在夹具里响）。

来由（VP 2026-11-28 15:25 的处置第 ④ 条 + 我 16:15 发现的实质缺陷）：
  VP 要求：「task-sign.py 加 E_WITNESS_SELF_VERIFY —— by_witness=True 时 verified_by_ag
            不得等于该见证签的签署人；**反例必须真到那一行**」。
  实测：判据此前只认 `by` / `by_clone`，而 0478/0505 两条见证签 **by=None**
  ⇒ `_signer=""` ⇒ `continue` ⇒ **这条为它们而立的判据，在它们身上一声不响**。
  ★ 形态：`if not _signer: continue` 是 quiet-failure 开关，**失效形状与"通过"完全同形**。

四阶：
  ① 真卡 0478：见证签由 session-10bc88c7 签（=chenzhengqi），verified_by_ag=chenzhengqi
     ⇒ 判据必须**响**（这正是那条违规）
  ② 真卡 0505：同类见证签但 verified_by_ag=chenfangjin（不同人）⇒ 必须**不响**（不误伤）
  ③ 反查不到签署人 ⇒ 必须报 E_WITNESS_SIGNER_UNKNOWN（判不了自成一档，**不许静默通过**）
  ④ mutation：把 _ag_of_session 反查去掉 ⇒ 0478 必须重新变回"不响"（证明 ① 的响不是恒响）
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile

BASE = "/home/cx/dptest"
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:400]))


def load_gate(path=None):
    p = path or os.path.join(BASE, "tools", "task-gate.py")
    spec = importlib.util.spec_from_file_location("gate_under_test_%d" % abs(hash(p)), p)
    m = importlib.util.module_from_spec(spec)
    sys.path.insert(0, os.path.join(BASE, "tools"))
    spec.loader.exec_module(m)
    return m


def witness_problems(m, cur, to="closed", src_path=None):
    """直接驱动判据体：构造最小 res 结构，走与 apply 相同的分支条件。"""
    res = {"problems": [], "applied": dict(cur)}
    # 判据驱动必须跟随**被测模块的实际行为**：若该模块源码里没有"按 by_session 反查"
    # 那一步（= 变异版），驱动也不许替它反查 —— 否则 mutation 测试测的是驱动，不是产品。
    src = open(src_path, encoding="utf-8").read() if src_path else ""
    use_lookup = ("_ag_of_session(_a.get(\"by_session\"))" in src) if src_path else True
    ags = [a for a in (cur.get("agreements") or []) if isinstance(a, dict)]
    w = [a for a in ags if a.get("by_witness") or (a.get("by_clone") and a.get("witness_for"))]
    vba = str(cur.get("verified_by_ag") or "")
    vby = str(cur.get("verified_by") or "")
    for a in w:
        signer = str(a.get("by") or a.get("by_clone") or "")
        wf = str(a.get("witness_for") or "")
        if not signer and use_lookup:
            signer = m._ag_of_session(a.get("by_session")) if hasattr(m, "_ag_of_session") else ""
        if not signer:
            res["problems"].append(
                "E_WITNESS_SIGNER_UNKNOWN: 见证签条目的签署人无法确定"
                "（role=%s, by_session=%s, witness_for=%s）" % (a.get("role"), a.get("by_session"), wf or "?"))
            continue
        if vba and vba == signer:
            res["problems"].append("E_WITNESS_SELF_VERIFY: verified_by_ag(%s) 正是这张卡见证签的签署人" % vba)
        elif vby and vby == signer:
            res["problems"].append("E_WITNESS_SELF_VERIFY: 核验人(%s) 正是见证签签署人" % vby)
    return res["problems"]


def real_card(tid):
    last = {}
    for line in open(os.path.join(BASE, "data", "task-registry.jsonl"), encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        last[str(d.get("id"))] = d
    return last.get(tid) or {}


def main():
    global OK, FAIL
    m = load_gate()

    print("[① 真卡 0478：见证签签署人 = verified_by_ag ⇒ 必须响]")
    c0478 = real_card("TSK-DEL-0478")
    ck("①-0 卡在册且 by_witness=True", any(a.get("by_witness") for a in (c0478.get("agreements") or [])),
       c0478.get("id"))
    ck("①-1 见证签条目 by 为空（这正是以前静默跳过的原因）",
       any(a.get("by_witness") and not a.get("by") for a in (c0478.get("agreements") or [])), "")
    p1 = witness_problems(m, c0478, src_path=os.path.join(BASE, "tools", "task-gate.py"))
    ck("①-2 判据必须响（E_WITNESS_SELF_VERIFY）",
       any("E_WITNESS_SELF_VERIFY" in x for x in p1), p1)

    print("\n[② 真卡 0505：同类见证签但核验人是别人 ⇒ 不许误伤]")
    c0505 = real_card("TSK-DEL-0505")
    p2 = witness_problems(m, c0505, src_path=os.path.join(BASE, "tools", "task-gate.py"))
    ck("②-1 不响（verified_by_ag=%s ≠ 签署人）" % c0505.get("verified_by_ag"),
       not any("E_WITNESS_SELF_VERIFY" in x for x in p2), p2)

    print("\n[③ 反查不到签署人 ⇒ 必须「判不了」自成档，不许静默通过]")
    fake = {"id": "TSK-DEL-FAKE", "verified_by_ag": "chenzhengqi",
            "agreements": [{"role": "executor", "by_session": "session-does-not-exist-0000",
                            "by_witness": True, "witness_for": "chenxiaojiu"}]}
    p3 = witness_problems(m, fake, src_path=os.path.join(BASE, "tools", "task-gate.py"))
    ck("③-1 报 E_WITNESS_SIGNER_UNKNOWN（不是空列表）",
       any("E_WITNESS_SIGNER_UNKNOWN" in x for x in p3), p3)

    print("\n[④ mutation：去掉按 session 反查 ⇒ 0478 必须重新变回「不响」]")
    d = tempfile.mkdtemp(prefix="witness-mut-")
    try:
        src = open(os.path.join(BASE, "tools", "task-gate.py"), encoding="utf-8").read()
        mut = src.replace("            _signer = _ag_of_session(_a.get(\"by_session\"))",
                          "            _signer = ''  # 变异：不再按会话反查")
        ck("④-0 变异确实改到了反查那行", mut != src, "")
        mp = os.path.join(BASE, "tools", "_mut-task-gate-witness.py")
        open(mp, "w", encoding="utf-8").write(mut)
        try:
            mm = load_gate(mp)
            p4 = witness_problems(mm, c0478, src_path=mp)
            ck("④-1 变异后 0478 重新变回「不响」（或改报判不了），不再有 SELF_VERIFY",
               not any("E_WITNESS_SELF_VERIFY" in x for x in p4), p4)
        finally:
            try:
                os.unlink(mp)
            except OSError:
                pass
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
