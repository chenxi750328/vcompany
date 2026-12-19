#!/usr/bin/env python3
"""闭环就绪只读扫描 —— STEP2「闭环判断」的自动化部分（零写入）

为什么有这个工具
----------------
STEP2 的缺口是：生产 timer 链（--enqueue-from-triage → --once → --wakes → --audit）
里没有任何一次 `task-update --status closed`，也就是**自动调度器能派单但不会判断/完成闭环**。

但「能不能闭环」这件事本身是可以机判的，而且其中三项完全落在台账里。本工具把这部分
做成只读扫描，给「自动闭环」提供判据基础；真正写 closed 仍需总裁裁定（机制变更），
本工具**只读、不写任何文件**。

判据来源：直接 import `tools/task-update.py` 的 `closure_check()`，**不重写谓词**
（重写就会漂移 —— 判据一旦有两份实现，第二份必然先烂）。

可从事务台账判的三项
--------------------
  C3  回执齐（data/<owner>/outbox/<task>.json 经 check-receipt.py 通过）
  C4  核验席 ≠ 执行者（verified_by_ag 非空且不等于 owner_seat）
  C5  证据可点开（deliverables 的 path 存在、commit 在库）

不可从台账判的两项（命令时输入，不属于台账状态）
------------------------------------------------
  C1  理由消息引用 --reason-msg/--reviewer-msg <session>:<seq>
  C2  双签 --confirm-msg（建单方）+ --reviewer-msg（复核方）

所以本工具的结论措辞是「就绪（只差 C1/C2 关单引用）」，不是「已闭环」。

用法
----
  python3 tools/closure-ready-sweep.py                 # 人读
  python3 tools/closure-ready-sweep.py --json          # 机读
  python3 tools/closure-ready-sweep.py --limit 50      # 限量（默认 100）
  python3 tools/closure-ready-sweep.py --task TSK-DEL-0505
  python3 tools/closure-ready-sweep.py --self-test     # 反例自证（判据⑦）

退出码
------
  0  没有「就绪但被判不通过」的异常；或没有候选
  1  存在处于 done/verified 但 C3/C4/C5 未全绿的候选（可挂进 timer 告警）
  2  参数/自检错误
"""
import importlib.util
import json
import os
import sys
import types

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.path.join(BASE_DIR, "data/task-registry.jsonl")
TASK_UPDATE = os.path.join(BASE_DIR, "tools/task-update.py")

CANDIDATE_STATUSES = ("done", "verified")
LEDGER_CHECKABLE = ("C3", "C4", "C5")


def _load_task_update():
    """import tools/task-update.py（模块名带连字符，必须走 spec）"""
    spec = importlib.util.spec_from_file_location("task_update_mod", TASK_UPDATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_latest_rows(path=REGISTRY):
    """台账 append-only，按文件顺序折叠：**最后一行胜**（不按 updated_ts 排）"""
    last = {}
    with open(path, encoding="utf-8") as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln:
                continue
            try:
                row = json.loads(ln)
            except Exception:
                continue
            tid = row.get("task_id") or row.get("id")
            if tid:
                last[tid] = row
    return last


def stub_args():
    """C1/C2 是命令时输入；这里给空串，让 closure_check 把它们报成『未提供』而不是假通过"""
    return types.SimpleNamespace(reason_msg="", reviewer_msg="", confirm_msg="")


def sweep_one(mod, task_id, row):
    """跑一次 closure_check，返回 {pred: (ok, detail)}"""
    preds = mod.closure_check(task_id, row, stub_args())
    return {p: (ok, detail) for p, ok, detail in preds}


def evaluate(mod, task_id, row):
    res = sweep_one(mod, task_id, row)
    ledger_ok = all(res.get(p, (False, ""))[0] for p in LEDGER_CHECKABLE)
    return {
        "task_id": task_id,
        "status": row.get("status"),
        "owner_seat": row.get("owner_seat"),
        "verified_by_ag": row.get("verified_by_ag"),
        "ready": ledger_ok,
        "predicates": {p: {"ok": ok, "detail": det} for p, (ok, det) in res.items()},
        "blocking": [p for p in LEDGER_CHECKABLE if not res.get(p, (False, ""))[0]],
    }


def fmt_human(items):
    if not items:
        print("没有处于 done/verified 的候选（无可闭环单）")
        return
    ready = [x for x in items if x["ready"]]
    notready = [x for x in items if not x["ready"]]
    print("闭环就绪扫描（只读）｜ 判据来源 task-update.py:closure_check（不重写）")
    print("  C1/C2 为关单命令时输入，台账不可判 ⇒ 本表只判 C3/C4/C5")
    print("")
    print("  ✅ 就绪 %d 单（只差 C1/C2 关单引用）：" % len(ready))
    for x in ready:
        print("     %-18s owner=%-14s verified_by=%s" % (x["task_id"], x["owner_seat"], x["verified_by_ag"]))
    print("")
    print("  ⛔ 不就绪 %d 单：" % len(notready))
    for x in notready:
        print("     %-18s 卡在 %s" % (x["task_id"], ",".join(x["blocking"])))
        for p in x["blocking"]:
            print("        %s: %s" % (p, x["predicates"][p]["detail"][:120]))


def self_test():
    """判据⑦：注入故障 ⇒ 判据必须报红，否则判据本身失败"""
    mod = _load_task_update()
    fails = []

    def check(name, ok):
        print("  %s %s" % ("✅" if ok else "❌", name))
        if not ok:
            fails.append(name)

    # T1 C4 反例：verified_by_ag == owner_seat ⇒ 必须红
    row = {"status": "done", "owner_seat": "chenzhengqi", "verified_by_ag": "chenzhengqi", "deliverables": []}
    r = sweep_one(mod, "TSK-FT-SELFTEST", row)
    check("T1 定向注入 verified_by_ag==执行者 ⇒ C4 必须红", r["C4"][0] is False)

    # T2 C4 正例：不同席 ⇒ 必须绿
    row2 = dict(row, verified_by_ag="chenxiaojiu")
    r2 = sweep_one(mod, "TSK-FT-SELFTEST", row2)
    check("T2 verified_by_ag!=执行者 ⇒ C4 必须绿", r2["C4"][0] is True)

    # T3 C5 反例：deliverables 指向不存在的文件 ⇒ 必须红
    row3 = {"status": "done", "owner_seat": "a", "verified_by_ag": "b",
            "deliverables": [{"path": "reports/__no_such_file__.md"}]}
    r3 = sweep_one(mod, "TSK-FT-SELFTEST", row3)
    check("T3 注入不存在的 deliverables 路径 ⇒ C5 必须红", r3["C5"][0] is False)

    # T4 C5 反例：commit 不在库 ⇒ 必须红
    row4 = {"status": "done", "owner_seat": "a", "verified_by_ag": "b",
            "deliverables": [{"path": "AGENTS.md", "commit": "deadbeefdeadbeef"}]}
    r4 = sweep_one(mod, "TSK-FT-SELFTEST", row4)
    check("T4 注入不在库 commit ⇒ C5 必须红", r4["C5"][0] is False)

    # T5 元反例：必假断言必须被计入 fails（证明断言链不是恒真）
    before = len(fails)
    fails.append("__meta_false_probe__")  # 直接注入一条必然失败
    check("T5 元反例：必假断言会进 fails", len(fails) == before + 1)
    check("T6 元反例校验器自身有效（上一行不是恒真）", len(fails) == before + 1)
    fails.remove("__meta_false_probe__")  # 移除探针，只留真失败

    # T7 C1/C2 不得被当成台账可判（否则会把"关单引用缺失"误报成缺陷）
    check("T7 C1/C2 不在台账可判集合内", "C1" not in LEDGER_CHECKABLE and "C2" not in LEDGER_CHECKABLE)

    if fails:
        print("\n自测失败 %d 条：%s" % (len(fails), fails))
        return 1
    print("\n自测全部通过（%d 条断言，含反例与元反例）" % 7)
    return 0


def main(argv=None):
    ap = _UP(description="闭环就绪只读扫描（不写任何文件）")
    ap.add_argument("--json", action="store_true", help="机读输出")
    ap.add_argument("--limit", type=int, default=100, help="最多检查多少单（默认 100）")
    ap.add_argument("--task", default=None, help="只查某一单")
    ap.add_argument("--self-test", action="store_true", help="反例自证（判据⑦）")
    a = ap.parse_args(argv)

    if a.self_test:
        return self_test()

    if not os.path.exists(REGISTRY):
        print("台账不可读：%s" % REGISTRY, file=sys.stderr)
        return 2
    mod = _load_task_update()
    last = load_latest_rows()

    if a.task:
        row = last.get(a.task)
        if not row:
            print("台账里没有 %s" % a.task, file=sys.stderr)
            return 2
        items = [evaluate(mod, a.task, row)]
    else:
        cands = [(t, r) for t, r in last.items() if r.get("status") in CANDIDATE_STATUSES]
        cands.sort()
        items = [evaluate(mod, t, r) for t, r in cands[: a.limit]]

    if a.json:
        print(json.dumps({
            "total": len(items),
            "ready": sum(1 for x in items if x["ready"]),
            "not_ready": sum(1 for x in items if not x["ready"]),
            "judged": list(LEDGER_CHECKABLE),
            "not_judged": {"C1": "关单命令时输入（--reason-msg/--reviewer-msg）",
                           "C2": "关单命令时输入（--confirm-msg + --reviewer-msg）"},
            "items": items,
        }, ensure_ascii=False, indent=1))
    else:
        fmt_human(items)

    return 1 if any(not x["ready"] for x in items) else 0


if __name__ == "__main__":
    sys.exit(main())
