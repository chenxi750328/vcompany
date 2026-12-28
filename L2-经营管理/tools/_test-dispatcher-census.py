#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：dispatcher_ag 盘点（缺字段 = unknown(legacy)，跨界不许混算）。

三阶：
  一阶（坏的东西必须被抓住）：夹具造「全缺字段」台账 ⇒ 若把缺失当跳过/当默认值，
       分母就不平（有值 + legacy ≠ 行数）⇒ ①-1 必红。
  二阶（正控）：有值行必须原样保留字面值；早于界标的有值行必须降级成 legacy（不是被信任）。
  三阶（变异）：把 missing 记成默认值 chenxiaojiu 的变体 ⇒ 必须红（这正是陈方思 §一 说的
       「默认值从代码里搬到统计里」），且红的位置可指出是分格不平 / legacy 归零。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "dispatcher-census.py")
sys.path.insert(0, os.path.join(BASE, "tools"))

P = F = 0
def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1; print("  ✅ %s" % name)
    else:
        F += 1; print("  ❌ %s  %r" % (name, detail))


def run(rows, boundary=None):
    """写夹具台账 + 可选界标，跑工具，返回 (rc, dict)。"""
    td = tempfile.mkdtemp(prefix="dac-")
    reg = os.path.join(td, "reg.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    env = dict(os.environ, TASK_REGISTRY=reg)
    if boundary is not None:
        bp = os.path.join(td, "b.json")
        json.dump(boundary, open(bp, "w", encoding="utf-8"))
        env["DISPATCHER_AG_BOUNDARY"] = bp
    else:
        env["DISPATCHER_AG_BOUNDARY"] = os.path.join(td, "absent.json")
    r = subprocess.run([sys.executable, TOOL, "--json"], capture_output=True, text=True, env=env, timeout=300)
    try:
        d = json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception:                                              # noqa: BLE001
        d = {"_raw": (r.stdout or "")[-300:], "_err": (r.stderr or "")[-300:]}
    return r.returncode, d


def main():
    print("[① 一阶：缺字段必须进桶，不许从分母里消失]")
    rc, d = run([{"id": "A"}, {"id": "B", "dispatcher_ag": "chenxiaojiu"}, {"id": "C"}])
    ck("①-1 三行两缺 ⇒ unknown(legacy)=2，且 有值+legacy = 行数（分格平）",
       d.get("missing_n") == 2 and d.get("has_n") == 1 and d.get("add_up") is True
       and d.get("labelled", {}).get("unknown(legacy)") == 2, d)
    ck("①-2 rc=3（有 legacy ⇒ FINDINGS，不是 0 全绿）", rc == 3, (rc, d.get("missing_n")))
    ck("①-3 有值行字面值原样保留（不许被改写成 legacy 也不许被合并）",
       d.get("labelled", {}).get("chenxiaojiu") == 1, d.get("labelled"))

    print("\n[② 二阶：界标 —— 早于界标的有值行也不可信]")
    rows = [{"id": "OLD", "dispatcher_ag": "chenxiaojiu", "created_ts": "2026-11-20T00:00:00"},
            {"id": "NEW", "dispatcher_ag": "chenzhengfei", "created_ts": "2026-11-29T00:00:00"}]
    rc, d0 = run(rows)
    ck("②-1 无界标 ⇒ cross_rev_comparable=False 且明写『不可』跨 rev 相加/比较",
       d0.get("cross_rev_comparable") is False and "不可" in str(d0.get("note")), d0.get("note"))
    rc, d1 = run(rows, boundary={"rev": "abc1234", "ts": "2026-11-27T00:00:00", "why": "夹具"})
    ck("②-2 有界标 ⇒ 早于界标的 OLD 降级 legacy（即使它有字面值），NEW 保留真值",
       d1.get("legacy_valued_n") == 1 and d1.get("labelled", {}).get("chenzhengfei") == 1
       and "chenxiaojiu" not in d1.get("labelled", {}), d1.get("labelled"))
    ck("②-3 界标已设且仍有 legacy ⇒ rc=3（不是一设界标就全绿）", rc == 3, rc)

    print("\n[③ 三阶：空台账 / 全有值]")
    rc, d = run([])
    ck("③-1 空台账 ⇒ rc=4（空检不可判，不是 0）", rc == 4, rc)
    rc, d = run([{"id": "N", "dispatcher_ag": "chenzhengfei", "created_ts": "2026-11-30T00:00:00"}],
                boundary={"rev": "abc1234", "ts": "2026-11-27T00:00:00"})
    ck("③-2 全有值且都晚于界标 ⇒ rc=0（正控：绿要能出现）",
       rc == 0 and d.get("missing_n") == 0, (rc, d.get("missing_n")))

    print("\n[④ 变异：把 missing 记成默认值（『默认值从代码搬到统计里』）]")
    # 变异体：把缺失行直接记成 chenxiaojiu，legacy 归零
    src = open(TOOL, encoding="utf-8").read()
    mut = src.replace('''        else:
            missing += 1''', '''        else:
            has["chenxiaojiu"] += 1''', 1)
    ck("④-0 变异锚点存在（换行/缩进变了 ⇒ 这条红是夹具坏了，不是工具变了）",
       mut != src, "锚点未命中")
    if mut != src:
        td = tempfile.mkdtemp(prefix="dac-mut-")
        mp = os.path.join(td, "mut.py")
        open(mp, "w", encoding="utf-8").write(mut)
        reg = os.path.join(td, "reg.jsonl")
        open(reg, "w", encoding="utf-8").write(json.dumps({"id": "A"}) + "\n")
        r = subprocess.run([sys.executable, mp, "--json"], capture_output=True, text=True,
                           env=dict(os.environ, TASK_REGISTRY=reg,
                                    DISPATCHER_AG_BOUNDARY=os.path.join(td, "absent.json")), timeout=300)
        try:
            dm = json.loads((r.stdout or "").strip().splitlines()[-1])
        except Exception:                                          # noqa: BLE001
            dm = {}
        ck("④-1 变异体把缺字段记成具体人 ⇒ 分格不平 / legacy 归零（我的 ①-1 断言必红）",
           dm.get("add_up") is False or dm.get("missing_n") == 0, dm)

    print("\n[⑤ 陈方思 12:42 §五：legacy 必须分「证明没 set 过」与「没有证据」]")
    rc5, d5 = run([
        {"id": "T1"},                                                    # 无 change_history ⇒ 无从判断
        {"id": "T2", "change_history": []},                              # 空列表 ⇒ 同样没有证据
        {"id": "T3", "change_history": [{"action": "note", "reason": "x"}]},   # 有轨迹但没 set 过
        {"id": "T4", "change_history": [{"action": "field_set", "field": "dispatcher_ag",
                                        "from": "chenxiaojiu", "to": ""}]},   # set 过又被清
    ])
    _why = d5.get("legacy_reason") or {}
    ck("⑤-1 无 change_history ⇒ **no_field_set_trace**（没有证据，不是证明没 set）",
       _why.get("no_field_set_trace") == 2, _why)
    ck("⑤-2 有轨迹但无 field_set ⇒ **no_field_set**（这才是证明没 set 过）",
       _why.get("no_field_set") == 1, _why)
    ck("⑤-3 set 过又被清 ⇒ **set_then_cleared**（与「从没写过」不同源，处置也不同）",
       _why.get("set_then_cleared") == 1, _why)
    ck("⑤-4 三类之和 == missing_n（分格要平，不许有第四种没名字的）",
       sum(_why.values()) == d5.get("missing_n"), (_why, d5.get("missing_n")))
    _src = open(TOOL, encoding="utf-8").read()
    ck("⑤-5 变异锚点存在（归因调用）", 'why[_legacy_reason(d)] += 1' in _src, "锚点未命中")
    if 'why[_legacy_reason(d)] += 1' in _src:
        _mp = os.path.join(BASE, "tools", "_mut_dac_why.py")
        _mut = _src.replace('why[_legacy_reason(d)] += 1', 'why["legacy"] += 1', 1)
        try:
            open(_mp, "w", encoding="utf-8").write(_mut)
            td = tempfile.mkdtemp(prefix="dacm-")
            reg = os.path.join(td, "reg.jsonl")
            open(reg, "w", encoding="utf-8").write(json.dumps({"id": "T1"}, ensure_ascii=False) + "\n")
            env = dict(os.environ, TASK_REGISTRY=reg,
                       DISPATCHER_AG_BOUNDARY=os.path.join(td, "absent.json"))
            rm = subprocess.run([sys.executable, _mp, "--json"], capture_output=True, text=True, env=env, timeout=300)
            dm5 = {}
            for _ln in (rm.stdout or "").strip().splitlines():
                try:
                    dm5 = json.loads(_ln)
                except Exception:                                  # noqa: BLE001
                    pass
            ck("⑤-6 变异：归因不分两类 ⇒ ⑤-1 必红（证明这条绿由 _legacy_reason 产生）",
               (dm5.get("legacy_reason") or {}).get("no_field_set_trace") != 1, dm5.get("legacy_reason"))
        finally:
            if os.path.exists(_mp):
                os.unlink(_mp)

    print("\n判据：✅%d ❌%d" % (P, F))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
