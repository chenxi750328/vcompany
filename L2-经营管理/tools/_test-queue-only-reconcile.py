#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-queue-only-reconcile.py — queue_only 对账的判据自证（陈方思 2026-12-07 20:5x 要求的三阶）。

为什么需要它（他自己说的那句话）：
    `missing=[]` 是**空集**，空集恒真 ⇒ "对账没问题" 与 "对账根本没在报" 长得一模一样。
    所以必须有负控：故意造一条既不在板面也不在归档的行，`missing` 必须非空且 `ok=false`。

三阶：
  ① 坏实现会被抓：喂一条"消失"的行 ⇒ missing 非空、ok=False
  ② 好实现能过：喂"板上已有 / 已归档"的行 ⇒ missing 空、ok=True
  ③ 负控（防恒真）：同一份数据里同时放消失行与已归档行 ⇒ 只有消失的那条进 missing

跑法：python3 tools/_test-queue-only-reconcile.py    退出码 0=全过 / 1=有红
"""
import importlib.util
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "auto-president-todo.py")


def load_mod():
    spec = importlib.util.spec_from_file_location("apt_under_test", TOOL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def write_queue(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def card(cid, **kw):
    d = {"id": cid, "task_id": cid, "category": "GATE_SIGNOFF_GAP"}
    d.update(kw)
    return d


CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn
    return deco


@case("① 坏实现会被抓：队列里有一条既不在板面也不在归档 ⇒ missing 必须非空、ok=False")
def _(m):
    tmp = tempfile.mktemp(suffix=".jsonl")
    try:
        write_queue(tmp, [dict(card("RUL-GATE-SIGNOFF-GAP-TEST-A"), status="queued")])
        m.QUEUE = tmp
        r = m._reconcile_queue_only([], [], archived_ids=set())
        ok = (r["in_queue"] == 1 and r["missing"] == ["RUL-GATE-SIGNOFF-GAP-TEST-A"] and r["ok"] is False)
        return ok, r
    finally:
        os.path.exists(tmp) and os.unlink(tmp)


@case("② 好实现能过：同一条行已上板（task_id_source=queue_only）⇒ missing 空、ok=True")
def _(m):
    tmp = tempfile.mktemp(suffix=".jsonl")
    try:
        write_queue(tmp, [dict(card("RUL-GATE-SIGNOFF-GAP-TEST-B"), status="queued")])
        m.QUEUE = tmp
        items = [{"id": "RUL-GATE-SIGNOFF-GAP-TEST-B", "task_id_source": "queue_only"}]
        r = m._reconcile_queue_only(items, [], archived_ids=set())
        ok = (r["in_queue"] == 1 and r["missing"] == [] and r["ok"] is True)
        return ok, r
    finally:
        os.path.exists(tmp) and os.unlink(tmp)


@case("③ 负控（防空集恒真）：消失行与已归档行同时存在 ⇒ 只有消失那条进 missing")
def _(m):
    tmp = tempfile.mktemp(suffix=".jsonl")
    try:
        write_queue(tmp, [
            dict(card("RUL-GATE-SIGNOFF-GAP-TEST-GONE"), status="queued"),
            dict(card("RUL-GATE-SIGNOFF-GAP-TEST-ARCH"), status="queued"),
        ])
        m.QUEUE = tmp
        r = m._reconcile_queue_only([], [], archived_ids={"RUL-GATE-SIGNOFF-GAP-TEST-ARCH"})
        ok = (r["in_queue"] == 2
              and r["missing"] == ["RUL-GATE-SIGNOFF-GAP-TEST-GONE"]
              and r["retired_in_archive"] == ["RUL-GATE-SIGNOFF-GAP-TEST-ARCH"]
              and r["ok"] is False)
        return ok, r
    finally:
        os.path.exists(tmp) and os.unlink(tmp)


@case("④ 不吞真缺卡：TSK-* 自指但不在册 ⇒ 必须落 malformed，且**不得**被标成 queue_only")
def _(m):
    # ★ 2026-12-07 22:2x 陈方思用变异体试出来的假绿：
    #   我原来的 ④ 调用 `_reconcile_queue_only`（对账侧），而 `task_id_source=queue_only`
    #   的**分类**发生在 `trace_board_items`。传 items=[] ⇒ 那条 TSK 行根本没被分类过，
    #   in_queue 恒为 0，与分类器怎么判无关 ⇒ 把分类条件里的 `not tid.startswith("TSK-")`
    #   去掉（变异体），④ 照样全绿。这是"标题测 A、断言测 B"，也是"空集恒真"的另一种长相：
    #   **被测对象收到的是空输入**。
    #   修法：让分类器真的跑一遍，断言它把这条落进 malformed，且没给 queue_only 标记。
    tmp = tempfile.mktemp(suffix=".jsonl")
    try:
        write_queue(tmp, [dict(card("TSK-DEC-9999"), status="queued")])
        m.QUEUE = tmp
        item = dict(card("TSK-DEC-9999"), task_id="TSK-DEC-9999")
        stats = m.trace_board_items([item], registry_ids=set(), archived_ids=set())
        mal = [x.get("id") for x in (stats.get("malformed") or [])]
        qonly = [c for c in [item] if str(c.get("task_id_source") or "") == "queue_only"]
        ok = ("TSK-DEC-9999" in mal) and not qonly
        return ok, {"malformed": mal, "task_id_source": item.get("task_id_source")}
    finally:
        os.path.exists(tmp) and os.unlink(tmp)


@case("⑤ 退场行不算活：最后一行 status=withdrawn ⇒ in_queue 不计数")
def _(m):
    tmp = tempfile.mktemp(suffix=".jsonl")
    try:
        write_queue(tmp, [
            dict(card("RUL-GATE-SIGNOFF-GAP-TEST-C"), status="queued"),
            {"id": "RUL-GATE-SIGNOFF-GAP-TEST-C", "status": "withdrawn"},
        ])
        m.QUEUE = tmp
        r = m._reconcile_queue_only([], [], archived_ids=set())
        ok = (r["in_queue"] == 0 and r["ok"] is True)
        return ok, r
    finally:
        os.path.exists(tmp) and os.unlink(tmp)


def main():
    # ★ 2026-12-07 23:4x 陈方思实测出的坑（不是理论）：
    #   拷到 /tmp 的副本缺同级模块 ⇒ ModuleNotFoundError 打在栈里，**5 条断言一条没跑**，
    #   而输出看着像"跑完红了"（都有非零 rc）。「没跑」与「跑了红」必须分开，否则
    #   迟早有人把崩溃当通过、或把崩溃当失败去改对的代码。
    #   判据：加载失败 ⇒ E_IMPORT_FAILED(rc=3)；执行数 != 用例数 ⇒ E_CASES_NOT_RUN(rc=2)。
    try:
        m = load_mod()
    except Exception as e:
        print("❌ E_IMPORT_FAILED: 被测模块加载失败，断言一条未跑（这**不是**测试失败）")
        print("   ", type(e).__name__ + ": " + str(e)[:200])
        return 3

    red = 0
    ran = 0
    for name, fn in CASES:
        try:
            ok, detail = fn(m)
            ran += 1
        except Exception as e:
            ok, detail = False, {"exception": str(e)[:160]}
            ran += 1
        print(("✅ " if ok else "❌ ") + name)
        if not ok:
            red += 1
            print("     实测:", json.dumps(detail, ensure_ascii=False)[:260])
    print("-" * 68)
    if ran != len(CASES):
        print("判据：❌ E_CASES_NOT_RUN 执行 %d / 用例 %d（没跑完 ≠ 跑红了，rc=2）" % (ran, len(CASES)))
        return 2
    print("判据：✅ %d ❌ %d（执行 %d/%d）" % (len(CASES) - red, red, ran, len(CASES)))
    return 0 if red == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
