#!/usr/bin/env python3
"""test-auto-president-todo-filter.py —— is_board_worthy() 回归测试（只读被测程序）

被测：/home/cx/dptest/tools/auto-president-todo.py 的 is_board_worthy()
背景：WO-BUG-PROMOTE-FILTER-20261030。修复前 internal 噪声表混入红线类别名
（「高严重度批注未闭环」「GATE_SIGNOFF-GAP」「HIGH_SEV_ANNOTATION」「AUDIT_REJECTED」
「INDEPENDENT_REVIEW_ASSIGN」），子串命中即排除 → 红线件被自己的过滤器杀掉，
171130（签名账本 38 行丢失，HIGH_SEV_ANNOTATION_OPEN）结构性不上总裁台。
修复：category ∈ 6 触发类别 → 无条件 True；子串噪声过滤只作用于非触发类别行。

覆盖：
  A  6 个触发类别行（含带噪声子串的标题）→ 必须 True（无条件上台）
  B  171130 行的仓库内夹具（原读生产 queue，11-19 轮转后改为 fixture，标题保留噪声词）
  C  非触发类别行：patrol / 巡检 / gate-live / 审计细节等内部跟踪噪声 → 仍 False（噪声过滤保留）
  D  非触发类别行：既无触发类别、又无 genuine 词 → False
  E  6 触发类别集合常量本身与真源一致（防删白名单绕过）

用法：python3 tools/test-auto-president-todo-filter.py
退出码：0 全部通过；1 有 FAIL
纪律：只 import 被测函数，不写盘、不改任何真实文件。
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

TARGET = Path("/home/cx/dptest/tools/auto-president-todo.py")
QUEUE = Path("/home/cx/dptest/reports/president-pending-queue.jsonl")

# ── B 段夹具（2026-11-24 修复：原本读生产队列里的真实行，队列 11-19 15:25 轮转后该行消失 ⇒ 长期假红）
# 事实链：现役 queue 1 行、bak 2 行均无该 id；同 id 卡片仍保存在
#   reports/pending-rulings-BACKUP-20261031.json（title/kind/severity 为原文）
# 原**队列行**已随轮转丢失，故此处按同 id 卡片 title + 真源触发类别重建为**夹具**（标注非原始行）。
# 目的不变：标题里带「高严重度批注未闭环」这个噪声词，验证 category 白名单优先于子串噪声过滤。
FIXTURE_171130 = {
    "ts": "2026-10-29T17:13:00+08:00",
    "id": "RUL-HIGH-SEV-ANNOTATION-OPEN-20261029-171130",
    "category": "HIGH_SEV_ANNOTATION_OPEN",
    "doc": "reports/signature-ledger-1602-rebase.md",
    "target": None,
    "title": "高严重度批注未闭环（声明-1602rebase事故签名账本3）：请裁，请裁。",
    "options": "[]",
    "note": "签名账本 38 行丢失（2026-10-29 16:02 rebase 事故）",
}

# 真源：reports/president-approval-triggers.json / docs/02-org/总裁裁决上台纪律_V1.md
SIX_CATEGORIES = {
    "HIGH_SEV_ANNOTATION_OPEN",
    "CCB_UNRULED",
    "AUDIT_REJECTED_NEEDS_RERULE",
    "GATE_SIGNOFF_GAP",
    "BUDGET_COST_CHANGE",
    "INDEPENDENT_REVIEW_ASSIGN",
}

FAILS = []


def check(name, cond, detail=""):
    ok = bool(cond)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
    if not ok:
        FAILS.append(name)


def load_module():
    spec = importlib.util.spec_from_file_location("apt", TARGET)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    mod = load_module()
    f = mod.is_board_worthy

    print("A. 6 触发类别行（标题含噪声子串）→ 必须 True")
    # 每条都故意塞一个 internal 噪声词，验证 category 白名单优先
    noisy_titles = {
        "HIGH_SEV_ANNOTATION_OPEN": "高严重度批注未闭环（某文档）：请裁",
        "CCB_UNRULED": "CCB 决议未裁决，patrol 报相关",
        "AUDIT_REJECTED_NEEDS_RERULE": "审计退回重裁 AUDIT-20261022",
        "GATE_SIGNOFF_GAP": "门禁签字缺口 gate-live 细节",
        "BUDGET_COST_CHANGE": "预算变更 巡检 记录",
        "INDEPENDENT_REVIEW_ASSIGN": "指派复核人 patrol 报",
    }
    for cat, title in noisy_titles.items():
        row = {"id": f"RUL-X-{cat}", "category": cat, "title": title, "note": title, "by": "test"}
        check(f"{cat} → True", f(row) is True)

    print("B. 171130 行（夹具，标题含噪声词）→ 必须 True")
    check("171130 category=HIGH_SEV_ANNOTATION_OPEN",
          FIXTURE_171130.get("category") == "HIGH_SEV_ANNOTATION_OPEN",
          str(FIXTURE_171130.get("category")))
    check("171130 → True", f(FIXTURE_171130) is True)
    # 生产队列若仍存该行，顺带交叉比对（不设断言：队列轮转不再影响本测试）
    prod_hit = None
    try:
        for line in QUEUE.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("id") == FIXTURE_171130["id"]:
                prod_hit = row
                break
    except FileNotFoundError:
        prod_hit = None
    if prod_hit is not None:
        print(f"  [INFO] 生产队列仍有该行，交叉比对 category={prod_hit.get('category')!r}")
    else:
        print("  [INFO] 生产队列无该行（2026-11-19 轮转），B 段已改用仓库内夹具，不再依赖生产数据")

    print("C. 非触发类别行：内部跟踪噪声 → 仍 False（噪声过滤保留）")
    noise_rows = [
        {"id": "RUL-PATROL-1", "category": "PATROL_INTERNAL",
         "title": "patrol 报：巡检发现 gate-live 抖动", "note": "patrol 报"},
        {"id": "RUL-PATROL-2", "category": "NOISE",
         "title": "巡检日志归档，请知悉", "note": "巡检"},
        {"id": "RUL-PATROL-3", "category": "NOISE",
         "title": "gate-live 细节排查完成", "note": "gate-live"},
        {"id": "RUL-PATROL-4", "category": "NOISE",
         "title": "signature-replay 例行跑批", "note": "signature-replay"},
    ]
    for row in noise_rows:
        check(f"{row['id']} → False", f(row) is False)

    print("D. 非触发类别、无触发类别、无 genuine 词 → False")
    d_row = {"id": "RUL-D-1", "category": "OTHER",
             "title": "随手记录一条内部备注", "note": "内部备注"}
    check("D 行 → False", f(d_row) is False)

    print("E. 白名单常量与真源 6 类一致（防删白名单绕过）")
    const = set(getattr(mod, "PRESIDENT_TRIGGER_CATEGORIES", set()))
    check("PRESIDENT_TRIGGER_CATEGORIES == 真源 6 类", const == SIX_CATEGORIES,
          f"const={sorted(const)}")

    print()
    if FAILS:
        print(f"FAIL {len(FAILS)}: {FAILS}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
