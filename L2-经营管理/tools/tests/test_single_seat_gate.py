#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_single_seat_gate.py — 单席任务双签豁免（PROP-20261109-single-seat-gate）判据用例

验的是 task-intent.check_agreement() 的放行/拦截边界：
  正例 1 条 + 反例 3 条（纯函数，不写台账）。

配套（真机反例，由报告给出）：
  - 单席任务 `closed` 时缺 verified_by_ag ⇒ task-gate 报 E_SINGLE_SEAT_NO_REVIEW
  - 核验人 == owner_seat            ⇒ task-gate 报 E_SELF_VERIFY

用法：python3 tools/tests/test_single_seat_gate.py   退出码 0 通过
"""
import importlib.util
import os
import sys

TI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "task-intent.py")
_spec = importlib.util.spec_from_file_location("task_intent", TI)
ti = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ti)

A = "session-aaaa-1111"
B = "session-bbbb-2222"


def base_row():
    return {
        "id": "TSK-TEST-1",
        "title": "单席任务门禁判据测试",
        "acceptance_criteria": "单席任务免 executor 签，但关单必须有独立核验",
        "test_cases": ["用例一：声明单席后双签校验放行", "用例二：未声明时仍然拦截"],
        "owner_seat": "chenxiaojiu",
        "status": "open",
    }


def with_dispatcher(row, sid=A):
    h = ti.intent_hash(row)["hash"]
    row = dict(row)
    row["agreements"] = [{"role": "dispatcher", "by_session": sid, "intent_hash": h}]
    return row, h


CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn)); return fn
    return deco


@case("正例：声明 single_seat 且声明会话=dispatcher 会话 ⇒ 放行（免 executor）")
def c1():
    row, h = with_dispatcher(base_row())
    row["single_seat"] = {"declared_by_session": A, "policy": "single-seat-v1",
                          "reason": "建单者与执行者为同一席（VP 单席任务）"}
    r = ti.check_agreement(row)
    assert r["ok"], f"应放行，实际 {r['problems']}"
    assert r.get("single_seat_exempt") is True, "应标记 single_seat_exempt"


@case("反例1：未声明 single_seat 且缺 executor ⇒ 仍然拦截（不得放宽）")
def c2():
    row, _ = with_dispatcher(base_row())
    r = ti.check_agreement(row)
    assert not r["ok"], "未声明时不该放行"
    assert any("E_NOT_DOUBLE_SIGNED" in p for p in r["problems"]), r["problems"]


@case("反例2：single_seat 声明会话 ≠ dispatcher 会话 ⇒ 拦截")
def c3():
    row, _ = with_dispatcher(base_row(), sid=A)
    row["single_seat"] = {"declared_by_session": B, "policy": "single-seat-v1", "reason": "冒名声明"}
    r = ti.check_agreement(row)
    assert not r["ok"], "声明会话不一致不该放行"


@case("反例3：声明后改了 intent（hash 变）⇒ 拦截，需重签")
def c4():
    row, _ = with_dispatcher(base_row())
    row["single_seat"] = {"declared_by_session": A, "policy": "single-seat-v1", "reason": "单席"}
    row["test_cases"] = ["用例一：被改过的内容", "用例二：另一个内容"]
    r = ti.check_agreement(row)
    assert not r["ok"], "intent 变更后不该放行"
    assert any("E_HASH_MISMATCH" in p for p in r["problems"]), r["problems"]


def main() -> int:
    ok = fail = 0
    for name, fn in CASES:
        try:
            fn(); print(f"[PASS] {name}"); ok += 1
        except AssertionError as e:
            print(f"[FAIL] {name}\n      {e}"); fail += 1
        except Exception as e:
            print(f"[FAIL] {name}\n      {type(e).__name__}: {e}"); fail += 1
    print(f"\n[verdict] {'PASS' if fail == 0 else 'FAIL'}  passed={ok} failed={fail} total={len(CASES)}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
