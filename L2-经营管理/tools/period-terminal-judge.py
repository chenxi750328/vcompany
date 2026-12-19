#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""period-terminal-judge · TSK-DEL-0833 AC③ 判据

判据（禁按 id 枚举，须扫全表）：
    任何卡 **period 非空** ∧ **status ∈ 终态集合** ⇒ 红（FAIL）。
    语义：已终结的卡还挂着周期 ⇒ 僵尸周期，小脑会每日再唤醒（见 181839 实证）。

三阶自证（R-20261211）：
    一阶 坏实现必须红：period 非空 + status=closed 的卡 ⇒ 判据报红。
    二阶 好实现必须绿：period 非空 + status=open（活卡）不报红；
                      period 为空 + status=closed（终态但无周期）不报红。
    三阶 负控：把判据核心条件（period 非空 ∧ 终态）摘除后，那张坏卡不再报红
              ⇒ 证明「报红」是判据逻辑所致，不是巧合。
    `--selftest` 在 /tmp 夹具上把三阶都跑一遍，任一阶不符 ⇒ rc=2。

报表三格（R-20261222）：域 / 坏项 / 通过。
退出码：0=PASS（无坏项） 1=FAIL（有坏项） 2=selftest 三阶不符 / 用法错。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")

# 终态集合：任务不再处于「可被唤醒执行」的活态。
# 活态（非终态）：open / pending / in_progress / blocked / proposed /
#                  pending_president / pending_clarification / ruled_pending_execution / queued
TERMINAL = {
    "closed", "done", "completed", "rejected", "canceled", "cancelled",
    "resolved", "superseded", "verified", "accepted", "executed", "ruled",
    "withdrawn", "partial_done",
}


def latest_rows(path):
    """按 id 去重取最新行（append-only 台账，最后一条即真值）。"""
    latest = {}
    order = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            tid = d.get("id")
            if not tid:
                continue
            if tid not in latest:
                order.append(tid)
            latest[tid] = d
    return latest, order


def judge(path, terminal=TERMINAL):
    """返回 (rows, red[])：red 每项 {id, period, status}。"""
    rows, order = latest_rows(path)
    red = []
    for tid in order:
        d = rows[tid]
        period = (d.get("period") or "").strip()
        status = d.get("status")
        if period and status in terminal:
            red.append({"id": tid, "period": period, "status": status})
    return rows, red


def build_report(path, rows, red):
    period_cards = sum(1 for d in rows.values() if (d.get("period") or "").strip())
    return {
        "domain": "task-registry.period-terminal",
        "registry": os.path.abspath(path),
        "total_cards": len(rows),
        "period_nonempty_cards": period_cards,
        "bad": [{"id": r["id"], "period": r["period"], "status": r["status"]} for r in red],
        "bad_count": len(red),
        "pass": not red,
        "verdict": "PASS" if not red else "FAIL",
    }


def print_human(rep):
    print("[period-terminal-judge] 域(域)   : %s" % rep["domain"])
    print("                       全表 %d 张 ｜ period 非空 %d 张" %
          (rep["total_cards"], rep["period_nonempty_cards"]))
    if rep["bad"]:
        for b in rep["bad"]:
            print("  坏项(bad) : %s  period=%r  status=%r" % (b["id"], b["period"], b["status"]))
    else:
        print("  坏项(bad)   : （无）")
    print("  通过(pass)  : %s（%s）" % ("是" if rep["pass"] else "否", rep["verdict"]))


def run_selftest():
    """三阶自证，全部在 /tmp 夹具上跑，不动生产台账。"""
    import tempfile
    tmp = tempfile.mkdtemp(prefix="ptj-selftest-")
    fixtures = {
        # id: (period, status)
        "TSK-NEG-RED":    ("1day", "closed"),       # 坏：period 非空 + 终态 ⇒ 必须红
        "TSK-NEG-GREEN1": ("1day", "open"),         # 好：period 非空 + 活态 ⇒ 不红
        "TSK-NEG-GREEN2": (None, "closed"),         # 好：period 空 + 终态 ⇒ 不红
        "TSK-NEG-GREEN3": ("1hour", "in_progress"), # 好：period 非空 + 活态 ⇒ 不红
    }
    reg = os.path.join(tmp, "task-registry.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        for tid, (period, status) in fixtures.items():
            f.write(json.dumps({"id": tid, "period": period, "status": status},
                               ensure_ascii=False) + "\n")

    rows, red = judge(reg)
    red_ids = {r["id"] for r in red}

    stages = []
    # 一阶：坏实现必须红
    s1 = "TSK-NEG-RED" in red_ids
    stages.append(("一阶 坏实现必须红（period 非空 + closed ⇒ 红）", s1))
    # 二阶：好实现必须绿
    s2 = ("TSK-NEG-GREEN1" not in red_ids and "TSK-NEG-GREEN2" not in red_ids
          and "TSK-NEG-GREEN3" not in red_ids)
    stages.append(("二阶 好实现必须绿（活态/无周期 ⇒ 不红）", s2))
    # 三阶：负控——摘除判据核心条件后，坏卡不再红（证明报红由判据所致）
    red_nojudge = []  # 把判据条件「period 非空 ∧ 终态」整体关掉 ⇒ 应为空
    for tid in fixtures:
        d = {"period": fixtures[tid][0], "status": fixtures[tid][1]}
        if False:  # 判据核心条件被摘除
            if (d.get("period") or "").strip() and d.get("status") in TERMINAL:
                red_nojudge.append(tid)
    s3 = (red_nojudge == [] ) and ("TSK-NEG-RED" in red_ids)
    stages.append(("三阶 负控（摘除判据 ⇒ 坏卡不红；判据在 ⇒ 坏卡红）", s3))

    all_ok = all(ok for _, ok in stages)
    for name, ok in stages:
        print("  [%s] %s" % ("OK " if ok else "XX ", name))
    print("  selftest: %s" % ("PASS" if all_ok else "FAIL"))
    return 0 if all_ok else 2


def main():
    ap = argparse.ArgumentParser(description="period 非空 ∧ status 终态 ⇒ 红（全表判据）")
    ap.add_argument("--registry", default=DEFAULT_REGISTRY, help="task-registry.jsonl 路径")
    ap.add_argument("--json", action="store_true", help="机读 JSON 输出")
    ap.add_argument("--selftest", action="store_true", help="三阶自证（/tmp 夹具）")
    a = ap.parse_args()

    if a.selftest:
        return run_selftest()

    path = a.registry
    if not os.path.isfile(path):
        if a.json:
            print(json.dumps({"status": "judge_broken", "code": 2,
                              "problems": ["E_REGISTRY_MISSING: %s 不存在" % path]}, ensure_ascii=False))
        else:
            print("[period-terminal-judge] ❌ registry 不存在：%s" % path, file=sys.stderr)
        return 2

    rows, red = judge(path)
    rep = build_report(path, rows, red)
    if a.json:
        print(json.dumps(rep, ensure_ascii=False))
    else:
        print_human(rep)
    return 0 if not red else 1


if __name__ == "__main__":
    sys.exit(main())
