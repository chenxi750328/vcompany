#!/usr/bin/env python3
"""test-board-filter-0453.py — 台面三类过滤回归（TSK-DEL-0453）。

覆盖：
  P1 纯函数：测试样例 / 无实际效力 / e2e test
  P2 纯函数：纯汇总型（RUL-SUMMARY-* / 📋）
  P3 纯函数：台账终态
  P4 正例：标准六段卡不被误过滤；含“测试席”但不含“测试样例”不误伤
  P5 豁免：test_filter_exempt / restored_* 不杀
  I1 集成：造“测试样例+无实际效力”卡 ⇒ 不进 president_items，落 filtered 日志
  I2 集成：正常六段卡仍在 president_items，正文未改
  I3 集成：汇总卡、台账终态卡也不上台
  I4 复算：board_filter 摘要 board = candidate - filtered，filtered 日志 run_id 对齐
  I5 审计命令：board-filter-audit.py 退出 0 且输出等式 PASS

用法：python3 tools/test-board-filter-0453.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path("/home/cx/dptest/.worktrees/tsk-0453")
TOOLS = ROOT / "tools"
TARGET = TOOLS / "auto-president-todo.py"

FAILS = []
SIX = ("【问题】需要总裁确认 X。【背景】来源为测试夹具。【描述】只影响沙箱。"
       "【根因】流程未定义。【措施】批准后按 A 执行。【决策建议】建议 A；"
       "不裁会怎样：卡在待办台。")


def check(name, ok, detail=""):
    print(("  PASS  " if ok else "  FAIL  ") + name + (f"  [{detail}]" if detail else ""))
    if not ok:
        FAILS.append(name)


def load_module():
    sys.path.insert(0, str(TOOLS))
    sys.argv = ["test-board-filter-0453.py"]
    spec = importlib.util.spec_from_file_location("apt0453", TARGET)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def options():
    return [
        {"label": "A：批准", "detail": "按建议执行。"},
        {"label": "B：驳回", "detail": "退回补充材料。"},
    ]


def card(cid, title, note=SIX, task_id=None, **kw):
    c = {"id": cid, "title": title, "note": note, "options": options(),
         "action": "sign_verdict", "status": "pending_president"}
    if task_id:
        c["task_id"] = task_id
    c.update(kw)
    return c


def main():
    mod = load_module()

    print("P1 测试样例/无实际效力/e2e test")
    for title, expected in [
        ("测试样例，无实际效力，请裁", "test_sample"),
        ("正式卡：无实际效力，请裁", "test_sample"),
        ("e2e test，请裁", "test_sample"),
    ]:
        got = mod.board_filter_rule(card("TSK-DEC-9001", title, "x"), {})
        check(title, got == expected, str(got))

    print("P2 纯汇总型")
    for c in [card("RUL-SUMMARY-ANNOTATIONS", "📋 你的评审意见：74 条", "汇总"),
              card("RUL-SUMMARY-X", "批注汇总", "汇总")]:
        got = mod.board_filter_rule(c, {})
        check(c["id"], got == "summary_only", str(got))

    print("P3 台账终态")
    statuses = {"TSK-DEL-0451": "done", "TSK-DEL-0452": "in_progress"}
    got = mod.board_filter_rule(card("TSK-DEC-9002", "正常请裁", SIX, "TSK-DEL-0451"), statuses)
    check("done ⇒ ledger_terminal", got == "ledger_terminal", str(got))
    got = mod.board_filter_rule(card("TSK-DEC-9003", "正常请裁", SIX, "TSK-DEL-0452"), statuses)
    check("in_progress ⇒ 不误杀", got is None, str(got))

    print("P4 正例/弱词")
    got = mod.board_filter_rule(card("TSK-DEC-9004", "标准六段卡：是否批准？", SIX), {})
    check("标准六段卡 ⇒ None", got is None, str(got))
    got = mod.board_filter_rule(card("TSK-DEC-9005", "测试席是否批准该口径？", SIX), {})
    check("含『测试席』但不是测试样例 ⇒ None", got is None, str(got))

    print("P5 豁免")
    c = card("TSK-DEC-9006", "测试样例，无实际效力", "x", test_filter_exempt=True)
    check("test_filter_exempt ⇒ None", mod.board_filter_rule(c, {}) is None)
    c = card("TSK-DEC-9007", "正常请裁", SIX, "TSK-DEL-0451", test_filter_exempt=True)
    check("test_filter_exempt 但仍台账终态 ⇒ ledger_terminal",
          mod.board_filter_rule(c, statuses) == "ledger_terminal")

    print("I1-I5 集成：跑真实 main()，全部临时路径")
    tmp = Path(tempfile.mkdtemp(prefix="board-filter-0453-"))
    try:
        pending = tmp / "pending-rulings.json"
        registry = tmp / "task-registry.jsonl"
        filtered = tmp / "board-filtered.jsonl"
        queue = tmp / "queue.jsonl"
        annot = tmp / "annotations.jsonl"
        closes = tmp / "closes.jsonl"
        ccb = tmp / "ccb"
        ccb.mkdir()
        alert = tmp / "alerts.jsonl"
        hold = tmp / "hold"  # 不存在

        test_card = card("TSK-DEC-9101", "测试样例，无实际效力，请裁", "x",
                         "TSK-DEC-9101")
        positive = card("TSK-DEC-9102", "标准卡：是否批准 X？", SIX, "TSK-DEC-9102")
        summary = card("RUL-SUMMARY-ANNOTATIONS", "📋 你的评审意见：74 条", "汇总")
        terminal = card("TSK-DEC-9103", "正常终止卡：是否批准？", SIX, "TSK-DEL-0451")
        orig = {c["id"]: {"title": c["title"], "note": c["note"]}
                for c in (test_card, positive, summary, terminal)}

        pending.write_text(json.dumps({
            "president_items": [test_card, positive, summary, terminal],
            "incomplete_items": [], "archived_items": [],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        rows = [
            {"id": "TSK-DEC-9101", "status": "open", "title": "t"},
            {"id": "TSK-DEC-9102", "status": "open", "title": "t"},
            {"id": "TSK-DEC-9103", "status": "open", "title": "t"},
            {"id": "TSK-DEL-0451", "status": "done", "title": "terminal source"},
        ]
        registry.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                            encoding="utf-8")
        queue.write_text("", encoding="utf-8")
        annot.write_text("", encoding="utf-8")
        closes.write_text("", encoding="utf-8")

        env = os.environ.copy()
        env.update({
            "AUTO_PENDING": str(pending), "AUTO_QUEUE": str(queue),
            "TASK_REGISTRY": str(registry), "BOARD_FILTERED": str(filtered),
            "AUTO_ALERT_LOG": str(alert), "AUTO_CLEANUP_HOLD": str(hold),
            "BOARD_FILTER_LOG": str(tmp / "old-board-filter-log.jsonl"),
            "AUTO_BACKUP_DIR": str(tmp / "backup"),
        })
        os.environ.update(env)
        # 模块级常量已在 import 时定值；这里同步改到临时路径
        mod.PENDING = str(pending)
        mod.QUEUE = str(queue)
        mod.TASK_REGISTRY = str(registry)
        mod.BOARD_FILTERED = str(filtered)
        mod.ANNOT = str(annot)
        mod.CLOS = str(closes)
        mod.CCB_DIR = str(ccb)
        mod.ALERT_LOG = str(alert)
        mod.CLEANUP_HOLD = str(hold)
        mod.IS_PROD_TARGET = False
        mod._log_board_filter = mod._log_board_filter  # 保留真实实现，由 BOARD_FILTER_LOG 隔离

        old_argv = sys.argv
        sys.argv = ["auto-president-todo.py"]
        try:
            mod.main()
        finally:
            sys.argv = old_argv

        out = json.loads(pending.read_text(encoding="utf-8"))
        pres = [str(c.get("id")) for c in out.get("president_items") or []]
        vis = [str(c.get("id")) for c in out.get("display_visible") or []]
        arch = [c for c in out.get("archived_items") or []]
        bf = out.get("board_filter") or {}
        check("I1 测试卡不在 president_items", "TSK-DEC-9101" not in pres, str(pres))
        check("I1 测试卡落 filtered 日志", any(str(r.get("id")) == "TSK-DEC-9101"
              for r in [json.loads(x) for x in filtered.read_text(encoding="utf-8").splitlines() if x.strip()]))
        check("I2 正常卡仍在 president_items", "TSK-DEC-9102" in pres, str(pres))
        check("I2 正常卡在 display_visible", "TSK-DEC-9102" in vis, str(vis))
        check("I3 汇总卡不上台", "RUL-SUMMARY-ANNOTATIONS" not in pres)
        check("I3 台账终态卡不上台", "TSK-DEC-9103" not in pres)
        check("I4 候选=4 过滤=3 台账外上台=1",
              (bf.get("candidate_count"), bf.get("filtered_count"), bf.get("board_count")) == (4, 3, 1),
              str(bf))
        check("I4 等式", bf.get("board_count") == bf.get("candidate_count", 0) - bf.get("filtered_count", 0))
        frows = [json.loads(x) for x in filtered.read_text(encoding="utf-8").splitlines() if x.strip()]
        check("I4 日志条数=3", len(frows) == 3, str(len(frows)))
        check("I4 日志 run_id 对齐", all(r.get("run_id") == bf.get("run_id") for r in frows))
        check("I4 日志含 id+规则", all(r.get("id") and r.get("rule") for r in frows))
        # 正文不改：过滤后的 archived 副本与输入 title/note 一致
        for cid in ("TSK-DEC-9101", "RUL-SUMMARY-ANNOTATIONS", "TSK-DEC-9103"):
            ac = next((c for c in arch if str(c.get("id")) == cid), None)
            check(f"I5 {cid} 保留原文", bool(ac) and ac.get("title") == orig[cid]["title"]
                  and ac.get("note") == orig[cid]["note"], str(bool(ac)))

        audit = subprocess.run([sys.executable, str(TOOLS / "board-filter-audit.py"),
                                "--pending", str(pending), "--filtered", str(filtered)],
                               capture_output=True, text=True, env={**env, "PYTHONPATH": str(TOOLS)})
        check("I5 审计命令 exit=0", audit.returncode == 0, audit.stdout.strip()[:200])
        check("I5 审计输出等式 PASS", "等式 PASS" in audit.stdout, audit.stdout.strip()[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    if FAILS:
        print(f"FAIL {len(FAILS)}: {FAILS}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
