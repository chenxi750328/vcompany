#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0451 自测：T1 终结任务 skip / T2 正常 open 升级 / T3 bug 分流 / T4 分账。"""
import json
import os
import subprocess
import sys
import tempfile
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import cerebellum as cb  # noqa: E402
import escalation_gate as eg  # noqa: E402

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("PASS %s" % name)
    else:
        FAIL += 1
        print("FAIL %s %s" % (name, detail))


def write_rows(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def main():
    tmp = tempfile.mkdtemp(prefix="esc0451-")
    reg = os.path.join(tmp, "registry.jsonl")
    skip = os.path.join(tmp, "skipped.jsonl")
    queue = os.path.join(tmp, "queue.jsonl")
    os.environ["WAKE_REGISTRY"] = reg
    os.environ["CER_ESCALATION_SKIP"] = skip
    os.environ["CER_ESCALATION_SLEEP"] = "0"
    rows = [
        {"id": "T1", "title": "假闭环任务", "status": "closed", "period": None, "owner_seat": "chenxiaojiu"},
        {"id": "T2", "title": "值勤巡检任务", "status": "open", "period": "1h", "owner_seat": "chenxiaojiu"},
        {"id": "T3", "title": "无回执数据不一致", "status": "open", "period": "1h",
         "sub_type": "DEL-BUG", "bug_symptom": "无回执/数据不一致/字段缺失/计数不符"},
    ]
    write_rows(reg, rows)

    # T1：closed + period=None + streak 超阈值 ⇒ 必须 skip，不产生台面卡，留 skip 行
    calls = []

    def runner(cmd):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout='{"ok":true}', stderr="")

    ok, info = cb._escalate("T1", rows[0], {}, runner=runner)
    check("T1_skip_返回False", ok is False, repr((ok, info)))
    check("T1_skip_不调stage", calls == [], repr(calls))
    check("T1_skip_有reason", info.get("skipped") is True and info["gate"]["reason"] == "task_terminal", repr(info))
    lines = [json.loads(x) for x in open(skip, encoding="utf-8") if x.strip()]
    check("T1_skip_留skip行", len(lines) == 1 and lines[0]["task_id"] == "T1"
          and lines[0]["reason"] == "task_terminal", repr(lines))

    # T2：open 任务无回执 ⇒ 正常升级，六段齐（正例不误伤）
    ok2, info2 = cb._escalate("T2", rows[1], {}, runner=runner)
    check("T2_正常升级", ok2 is True and len(calls) == 1, repr((ok2, info2, calls)))
    if calls:
        cmd = calls[0]
        note = cmd[cmd.index("--note") + 1]
        six = ["【问题】", "【背景】", "【描述】", "【根因】", "【措施】", "【决策建议】", "【要您裁】", "【影响】"]
        check("T2_六段齐", all(x in note for x in six), note[:500])
        check("T2_category", cmd[cmd.index("--category") + 1] == "WAKE_ESCALATION")

    # T3：bug 分流 ⇒ 不调 stage；建 bug 单（stub）并留 bug_ref
    old = eg.create_bug_task
    eg.create_bug_task = lambda tid, latest, src=None: {"ok": True, "id": "TSK-DEL-BUG-STUB"}
    try:
        calls2 = []
        ok3, info3 = cb._escalate("T3", rows[2], {}, runner=lambda c: calls2.append(c) or SimpleNamespace(returncode=0, stdout="", stderr=""))
    finally:
        eg.create_bug_task = old
    check("T3_bug_skip", ok3 is False and info3.get("skipped") is True, repr((ok3, info3)))
    check("T3_bug_不调stage", calls2 == [], repr(calls2))
    check("T3_bug_有bug_ref", (info3.get("bug") or {}).get("id") == "TSK-DEL-BUG-STUB", repr(info3))
    lines = [json.loads(x) for x in open(skip, encoding="utf-8") if x.strip()]
    check("T3_bug_留skip行", any(x["task_id"] == "T3" and x.get("bug_ref") == "TSK-DEL-BUG-STUB" for x in lines), repr(lines))

    # T4：一条命令分账（产生一条真实升级行 + 现有 skip 行）
    with open(queue, "w", encoding="utf-8") as f:
        f.write(json.dumps({"category": "WAKE_ESCALATION", "doc": "T2"}) + "\n")
        f.write(json.dumps({"category": "OTHER", "doc": "X"}) + "\n")
    env = dict(os.environ, CER_ESCALATION_SKIP=skip, CER_PRESIDENT_QUEUE=queue)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "escalation-audit.py"), "--json"],
                       capture_output=True, text=True, env=env)
    try:
        audit = json.loads(r.stdout)
    except Exception:
        audit = {}
    check("T4_分账rc0", r.returncode == 0, r.stderr)
    check("T4_升级数", audit.get("escalated_total") == 1, repr(audit))
    check("T4_终结skip数", audit.get("skipped_terminal_total") == 1, repr(audit))
    check("T4_bugskip数", audit.get("skipped_bug_total") == 1, repr(audit))

    # T5：show 路径无副作用（closed/done 等）
    for st in ("done", "executed", "rejected", "canceled", "verified"):
        g = eg.precheck("T1", {"status": st, "period": "1h"}, reg)
        check("T5_%s_skip" % st, g["action"] == "skip" and g["reason"] == "task_terminal", repr(g))

    print("\nPASS %d / FAIL %d" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
