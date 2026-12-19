#!/usr/bin/env python3
"""STEP0 交付清单机判（工具 + SKILL 都在不在、关不关键）。

为什么单独有一个清单判据：八条判据测的是**行为**，没有一条测「该交付的东西到底交付了」。
总裁原话要求「交付TASK调度，执行，相关的接口工具，……相关的SKILL」——
行为绿了但 SKILL 没写/工具没落地，交付仍然不算完成。

判据：清单里每条 = (路径, 必须含有的标记)。缺文件 / 缺标记 ⇒ 该条 FAIL，整体 rc=1。
反例：`--negctl` 把清单里一条改成不存在的路径 ⇒ 必须报红（证明本判据不是恒真）。
"""
import argparse
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_E2E = os.path.expanduser("~/.dsh-02/skills/flow-e2e/SKILL.md")

# (类别, 路径, 必须含有的标记, 说明)
ITEMS = [
    ("tool", "tools/task-register.py", ["dedup_key"], "建单（去重键）"),
    ("tool", "tools/task-update.py", ["--status", "closed_ts", "closure_check"], "状态流转 + 关单谓词 C1–C7"),
    ("tool", "tools/task-sign.py", ["--role", "E_NOT_OWNER"], "双签（含代签拒）"),
    ("tool", "tools/task-amend.py", ["--check-case"], "用例逐条核验"),
    ("tool", "tools/run-layer.py", ["--wait-busy", "cannot_start"], "执行层（含繁忙等待）"),
    ("tool", "tools/dispatch-poll.py", ["schedule_fire", "emit_scheduler_event"], "调度轮询 + 周期触发"),
    ("tool", "tools/closure-ref.py", ["_event_text"], "取 C1 可用的 <sid>:<seq> 引用"),
    ("tool", "tools/check-receipt.py", ["CHECK_RECEIPT_ROOT"], "回执校验（夹具可指向 /tmp）"),
    ("skill", SKILL_E2E, ["6.1 关单命令序列", "closure-ref.py", "--wait-busy", "closed_ts"], "flow-e2e：关单配方 + 繁忙等待"),
    ("skill", "skills/task-dispatch/SKILL.md", ["dispatch-gate.py", "回执"], "task-dispatch：调度算法（0-token）"),
    ("judge", "tools/step0-acceptance-7.py", ["FATAL_LEG_FAILED"], "八判据总跑"),
    ("judge", "tools/criteria-08-e2e-matrix.py", ["E1", "E5"], "⑧ 每模版 E2E"),
    ("judge", "tools/step2-autosched-check.py", ["S12"], "STEP2 自动化腿"),
    ("judge", "tools/criteria-08-scheduler-route.py", ["active_scheduler", "C3_ledger_evidence"],
     "调度器可配置：登记表 == 实际事件收件人"),
    ("test", "tools/_test-periodic-leg.py", ["NameError", "dry_run"], "周期腿三阶自证"),
    ("test", "tools/_test-run-wait-busy.py", ["checked_busy_waited_expired"], "繁忙等待三阶自证"),
    ("tool", "tools/ag-chat-digest-flush.py", ["--expire-older-than", "--stats"], "摘要队列积压可见 + 过期作废"),
    ("test", "tools/_test-digest-expire.py", ["append-only", "误杀"], "过期作废三阶自证"),
    ("tool", "tools/timer-hold.py", ["--hold", "--query", "按令停"], "按令停 / 故障停 可区分"),
    ("test", "tools/_test-timer-hold.py", ["视为故障", "登记不许把判据改绿"], "停摆明账三阶自证"),
    ("judge", "tools/step0-golden-card.py", ["G3", "--negctl", "time_source"],
     "生产金卡：三席真闭环（派单≠执行≠核验）"),
    ("tool", "tools/step0-acceptance-package.py", ["生成件", "sha256"],
     "验收包生成器（数字取自命令原始输出，不手写）"),
]


def check(items):
    out = []
    for kind, path, marks, note in items:
        p = path if os.path.isabs(path) else os.path.join(BASE, path)
        row = {"kind": kind, "path": os.path.relpath(p, BASE) if p.startswith(BASE) else p,
               "note": note, "ok": False, "missing_marks": []}
        if not os.path.exists(p):
            row["missing_marks"] = ["<文件不存在>"]
        elif os.path.getsize(p) == 0:
            row["missing_marks"] = ["<空文件>"]
        else:
            src = open(p, encoding="utf-8", errors="replace").read()
            miss = [m for m in marks if m not in src]
            row["missing_marks"] = miss
            row["ok"] = not miss
            if kind in ("tool", "judge", "test") and p.endswith(".py"):
                import ast
                try:
                    ast.parse(open(p, encoding="utf-8", errors="replace").read())
                except SyntaxError as e:
                    row["ok"] = False
                    row["missing_marks"] = list(miss) + ["<语法错:%s>" % e.lineno]
        out.append(row)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--negctl", nargs="?", const="n1", choices=["n1", "n2"],
                    help="反例自证：n1=换成不存在的路径；n2=换成不存在的标记（文件仍在）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    items = list(ITEMS)
    if a.negctl == "n2":
        # N2（陈正齐 F2-6）：只测"缺文件"只证了一半 —— 「文件在但内容不对」必须也能判红。
        #   做法：把一条的必需标记换成不可能出现的乱码，文件照旧存在。
        kind, path, marks, note = items[0]
        items = [(kind, path, ["__MARK_THAT_CANNOT_EXIST__"], note + "（负控 N2：标记不存在）")] + items[1:]
    elif a.negctl:
        items = [("tool", "tools/__no_such_tool_negctl__.py", ["x"], "负控 N1：不存在的文件必须判红")] + items[1:]

    rows = check(items)
    bad = [r for r in rows if not r["ok"]]
    if a.negctl:
        # 负控期望：整体必须是红的
        ok = bool(bad)
        print("负控：%s（缺项 %d 条）" % ("✅ 判红（判据有效）" if ok else "❌ 仍判绿 ⇒ 判据恒真", len(bad)))
        return 0 if ok else 1

    if a.json:
        print(json.dumps({"items": rows, "total": len(rows), "fail": len(bad),
                          "verdict": "PASS" if not bad else "RED"}, ensure_ascii=False))
    else:
        for r in rows:
            print("  %s [%s] %s — %s%s" % ("✅" if r["ok"] else "❌", r["kind"], r["path"], r["note"],
                                           "" if r["ok"] else " 缺：%s" % ",".join(r["missing_marks"])))
        print("交付清单：%d 条 / 缺 %d 条" % (len(rows), len(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
