#!/usr/bin/env python3
"""_test-ruling-to-task-uniqueness.py — TSK-DEL-0954/T7：EXE 卡 id 唯一性硬校验判据。

范围（CCB-20261210 §1.2.2④「EXE 卡 id 唯一性 + 验收标准/用例」）：
  ① 硬校验：新建 EXE 卡时，若算出的 id 在台账已存在且 dedup_key 不同（= 不同裁决）
     ⇒ 该卡拒建（不写盘、rc≠0）。同 id 同 dedup_key ⇒ 非冲突（幂等场景）。
     反例背景：2026-11-27 事故 TSK-EXE-20261127-001..007 被两批裁决复用，
     末行胜把不同裁决的执行卡互相覆盖（存量 29 个复用 id 标注不重写，另册）。
  ② 新建 EXE 卡必须自带非空 acceptance_criteria 与 test_cases（执行卡可验收）。
  ③ 存量复用 id 的处置归标注册 reports/ccb/exe-id-reuse-annotation.jsonl（不重写，append-only）。

三阶自证（R-20261211）：
  ① 反例：构造 id 冲突 ⇒ build 必须拒建该卡且台账零写入。
  ② 好数据：无冲突 ⇒ 建卡成功、id 唯一、AC/用例非空、重跑幂等。
  负控：判据框架对假期望必须计红（R11）。

用法：python3 tools/_test-ruling-to-task-uniqueness.py   （rc=0 全过）
"""
import importlib.util
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "/home/cx/dptest/tools")

TOOL_PATH = "/home/cx/dptest/tools/ruling-to-task.py"
TZ = timezone(timedelta(hours=8))
FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ((" — " + detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def harness_selftest():
    before = len(FAILS)
    check("neg-control-intentional-fail", False)
    check("stage0-负控:框架对假期望确实计红", len(FAILS) == before + 1)
    FAILS.pop()


def _load_tool():
    if not os.path.exists(TOOL_PATH):
        return None
    spec = importlib.util.spec_from_file_location("rtt", TOOL_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _now_iso():
    return datetime.now(TZ).isoformat(timespec="seconds")


def _today_day():
    return datetime.now(TZ).strftime("%Y%m%d")


def _run_build(mod, reg_rows, sign_rows, apply):
    """把工具指到临时台账/签名文件跑 build，返回 (plan, rejected)。
    不动真台账；_commit_ledger 置 no-op（测试不产生 git 提交）。"""
    with tempfile.TemporaryDirectory() as td:
        reg = os.path.join(td, "registry.jsonl")
        signs = os.path.join(td, "signs.jsonl")
        with open(reg, "w", encoding="utf-8") as f:
            for r in reg_rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        with open(signs, "w", encoding="utf-8") as f:
            for s in sign_rows:
                f.write(json.dumps(s, ensure_ascii=False) + "\n")
        mod.REGISTRY = reg
        mod.SIGNS = signs
        mod._commit_ledger = lambda *a, **k: 0
        out = mod.build(apply=apply, since="2000-01-01T00:00:00+08:00")
        plan, rejected = out if isinstance(out, tuple) else (out, [])
        written = []
        if os.path.exists(reg):
            with open(reg, encoding="utf-8") as f:
                written = [json.loads(l) for l in f if l.strip()]
        return plan, rejected, reg_rows, written


def main():
    harness_selftest()
    mod = _load_tool()
    if mod is None:
        check("工具存在", False, TOOL_PATH)
        print("RESULT: %d FAIL" % len(FAILS))
        return 1

    # ---- 判据①a：find_id_collisions 纯函数（反例先行）----
    check("判据1a:存在 find_id_collisions 硬校验函数", callable(getattr(mod, "find_id_collisions", None)))
    if callable(getattr(mod, "find_id_collisions", None)):
        rows = [
            {"id": "TSK-EXE-20261210-001", "dedup_key": "ruling:TSK-DEC-0001:A"},
            {"id": "TSK-EXE-20261210-002", "dedup_key": "ruling:TSK-DEC-0002:A"},
            {"id": "TSK-DEL-9999"},  # 非 EXE，不参与
        ]
        # 反例：同 id 不同 dedup_key ⇒ 必须检出冲突
        coll = mod.find_id_collisions(rows, "TSK-EXE-20261210-001", "ruling:TSK-DEC-0003:A")
        check("判据1a-反例:同id不同裁决⇒检出冲突", len(coll) == 1 and "TSK-DEC-0001" in coll[0],
              repr(coll))
        # 好数据：同 id 同 dedup_key ⇒ 非冲突（幂等重跑）
        coll2 = mod.find_id_collisions(rows, "TSK-EXE-20261210-001", "ruling:TSK-DEC-0001:A")
        check("判据1a-好数据:同id同dedup⇒非冲突", coll2 == [], repr(coll2))
        # 好数据：不同 id ⇒ 非冲突
        coll3 = mod.find_id_collisions(rows, "TSK-EXE-20261210-009", "ruling:TSK-DEC-0009:A")
        check("判据1a-好数据:不同id⇒非冲突", coll3 == [], repr(coll3))
        # 反例：同 id 存量行无 dedup_key ⇒ 也算冲突（宁拒勿覆盖）
        rows_nodk = [{"id": "TSK-EXE-20261210-001"}]
        coll4 = mod.find_id_collisions(rows_nodk, "TSK-EXE-20261210-001", "ruling:TSK-DEC-0005:A")
        check("判据1a-反例:存量无dedup_key⇒冲突", len(coll4) == 1, repr(coll4))

    # ---- 判据①b：build 级反例——冲突卡必须拒建且零写入 ----
    day = _today_day()
    exist_row = {"id": "TSK-EXE-%s-001" % day, "dedup_key": "ruling:TSK-DEC-0001:A",
                 "title": "执行裁决 TSK-DEC-0001（A）", "status": "open"}
    sign_new = {"id": "TSK-DEC-0002", "choice": "A", "by": "总裁", "ts": _now_iso()}
    # 强制撞号：把编号函数钉死在 1，使新卡算出与存量同 id 的 TSK-EXE-<day>-001
    orig_seq = mod.next_exe_seq
    mod.next_exe_seq = lambda rows, d: 1
    try:
        plan, rejected, reg0, written = _run_build(mod, [exist_row], [sign_new], apply=True)
    finally:
        mod.next_exe_seq = orig_seq
    check("判据1b-反例:撞号卡被拒建(plan为空)", plan == [], repr(plan))
    check("判据1b-反例:rejected非空且指明冲突", len(rejected) == 1 and rejected[0].get("conflicts"),
          json.dumps(rejected, ensure_ascii=False))
    check("判据1b-反例:台账零写入(append-only)", len(written) == len(reg0),
          "%d -> %d" % (len(reg0), len(written)))

    # ---- 判据②：好数据——无冲突建卡成功 + AC/用例非空 + 幂等 ----
    plan2, rejected2, reg02, written2 = _run_build(mod, [], [sign_new], apply=True)
    check("判据2-好数据:无冲突建卡成功", len(plan2) == 1 and rejected2 == [],
          json.dumps(rejected2, ensure_ascii=False))
    check("判据2-好数据:落盘1行", len(written2) == len(reg02) + 1)
    card = written2[-1] if written2 else {}
    check("判据2-好数据:id唯一且格式正确",
          str(card.get("id") or "").startswith("TSK-EXE-%s-" % day), repr(card.get("id")))
    check("判据2-好数据:dedup_key/source_ruling正确",
          card.get("dedup_key") == "ruling:TSK-DEC-0002:A" and card.get("source_ruling") == "TSK-DEC-0002",
          repr((card.get("dedup_key"), card.get("source_ruling"))))
    ac = str(card.get("acceptance_criteria") or "").strip()
    check("判据2-好数据:新卡自带非空acceptance_criteria", len(ac) >= 10, ac[:60])
    tc = card.get("test_cases")
    check("判据2-好数据:新卡自带非空test_cases",
          isinstance(tc, list) and len(tc) >= 1 and all(str(x.get("case") or "").strip() for x in tc),
          repr(tc)[:80])
    # 幂等：重跑同一签名 ⇒ 已建过，跳过，零新增
    plan3, rejected3, _, written3 = _run_build(mod, written2, [sign_new], apply=True)
    check("判据2-好数据:重跑幂等(已建过跳过)", plan3 == [] and len(written3) == len(written2),
          "%d -> %d" % (len(written2), len(written3)))

    # ---- 判据③：既有自测不回归 ----
    rc_st = mod._selftest()
    check("判据3:原selftest不回归", rc_st == 0)

    print("RESULT: %d FAIL" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())