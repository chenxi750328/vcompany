#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-ruling-exec.py —— 「裁决落账即建执行单」的判据自证（R-20261211 三阶）。

总裁 2026-12-04 16:33 裁 A（TSK-DEC-0862）：建卡 owner 必填 + 裁决落账即建执行单 + DEC 取消 SKIP_VP。
实证事故：TSK-DEC-0861 于 16:22:50 裁 A，卡片 row 变 ruled，**没有任何执行单** ⇒ 到 16:30 只有总裁
问「你没反应啊」才发现 ⇒ 裁决与执行之间没有台账级衔接。

一阶 坏件必红：
  · 选项未写「选后会发生什么」⇒ 执行单必须带兜底 AC（不许空 AC 混过去）
  · 老卡 owner_unresolved ⇒ 执行单必须 status=blocked_owner_missing 且 owner_missing=true（不许静默丢活）
  · 「驳回」不建执行单
二阶 好件必绿：
  · 选 A ⇒ 执行单 parent/choice/owner/AC 四件齐，AC 取自选项「选后会发生什么」
  · 卡片与执行单是**两行不同 id**（不是把裁决行改个字段冒充执行单）
  · 台账可查到（reg + exec 队列各一行）
三阶 负控：
  · 同卡同选项再裁一次 ⇒ 不新增第二张（幂等，返回 dup）
  · 同卡不同选项 ⇒ 允许新增（B 与 A 是不同活）
  · 生产口径：现行 pending 卡里 owner 缺失的比例（只报数，不改）
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile

ROOT = "/home/cx/dptest"
sys.path.insert(0, os.path.join(ROOT, "reviews-site"))
import exec_task  # noqa: E402

FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:200]) if not cond else ""))
    if not cond:
        FAILS.append(name)


def card(cid="TSK-DEC-T1", owner="chenxiaojiu", with_detail=True):
    det = ("选后会发生什么：改三处并在沙箱自证；执行人：陈小九-CTO" if with_detail else "只有一句说明")
    return {"id": cid, "owner_seat": owner, "status": "pending",
            "ruling": {"status": "pending",
                       "options": [{"label": "A：方案一", "detail": det},
                                   {"label": "B：方案二", "detail": det},
                                   {"label": "C：方案三", "detail": det}]}}


def sandbox():
    d = tempfile.mkdtemp(prefix="ruleexec-")
    reg = os.path.join(d, "task-registry.jsonl")
    open(reg, "w").close()
    q = os.path.join(d, "execq.jsonl")
    return d, reg, q


def main():
    print("[一阶] 坏件必红")
    d, reg, q = sandbox()
    r = exec_task.spawn(reg, card("TSK-DEC-N1", with_detail=False), "A", "总裁", "2026-12-04T17:00:00+08:00", q)
    chk("选项未写「选后会发生什么」⇒ 仍建单、AC 非空且来源标明 detail/fallback（不许空 AC 混过去）",
        bool(r) and bool(r["acceptance_criteria"].strip()) and r.get("ac_source") in ("detail", "fallback"),
        r and (r.get("ac_source"), r.get("acceptance_criteria")))
    # ★ 2026-12-05：卡片 owner 缺失时，**选项里写了执行人就按执行人派**（旧行为是一律 blocked）。
    #   所以这两条必须分开验，否则"解出执行人"会被当成"丢活"：
    #   N2 无执行人 ⇒ 仍 blocked（负控还在）；N2b 有执行人 ⇒ 解出且不 blocked（新增正控）。
    # N2 必须**没有执行人可解**才验得到 blocked 分支：基准夹具的 detail 里带「执行人：陈小九-CTO」，
    # 用它会先被解出来 ⇒ 这不是判据坏，是夹具选错了格（2026-12-05 实测踩过）。
    _C2 = card("TSK-DEC-N2", owner=None, with_detail=False)
    r2 = exec_task.spawn(reg, _C2, "A", "总裁", "2026-12-04T17:00:01+08:00", q)
    chk("老卡 owner_unresolved 且选项没写执行人 ⇒ blocked_owner_missing（活不丢，但标红）",
        bool(r2) and r2["status"] == "blocked_owner_missing" and r2["owner_missing"] is True, r2 and r2.get("status"))
    _C2b = card("TSK-DEC-N2b", owner=None)
    _C2b["ruling"]["options"] = [{"label": "A：x",
                                  "detail": "选后会发生什么：出件。执行人：陈正齐（见证 陈方瑟）。代价：1 天。"}]
    r2b = exec_task.spawn(reg, _C2b, "A", "总裁", "2026-12-04T17:00:01+08:00", q)
    chk("老卡 owner_unresolved 但选项写了执行人 ⇒ 解出 owner、不 blocked（派对人优先于标红）",
        bool(r2b) and r2b["status"] == "pending" and r2b["owner_seat"] == "chenzhengqi"
        and r2b["owner_missing"] is False, r2b and (r2b.get("owner_seat"), r2b.get("status")))
    r3 = exec_task.spawn(reg, card("TSK-DEC-N3"), "驳回", "总裁", "2026-12-04T17:00:02+08:00", q)
    chk("「驳回」不建执行单", r3 is None, r3)
    shutil.rmtree(d, ignore_errors=True)

    print("[二阶] 好件必绿")
    d, reg, q = sandbox()
    c = card("TSK-DEC-G1")
    r = exec_task.spawn(reg, c, "A", "总裁", "2026-12-04T17:01:00+08:00", q)
    chk("执行单 id 与父卡 id 不同（是新建单，不是改字段冒充）",
        r and r["id"].startswith("TSK-EXE-") and r["id"] != c["id"], r and r.get("id"))
    chk("parent/choice/owner 三件齐",
        r and r["parent"] == "TSK-DEC-G1" and r["ruled_choice"] == "A" and r["owner_seat"] == "chenxiaojiu", r)
    chk("AC 取自选项「选后会发生什么」（不是空、不是整段 detail）",
        r and "改三处并在沙箱自证" in r["acceptance_criteria"] and "执行人" not in r["acceptance_criteria"]
        and r.get("ac_source") == "option",
        r and (r.get("ac_source"), r.get("acceptance_criteria")))
    chk("执行人写进 note（可追溯谁干）", r and "陈小九" in (r.get("note") or ""), r and r.get("note"))
    regs = [json.loads(x) for x in open(reg, encoding="utf-8") if x.strip()]
    qs = [json.loads(x) for x in open(q, encoding="utf-8") if x.strip()]
    chk("台账两处留痕：registry 一行 + exec 队列一行", len(regs) == 1 and len(qs) == 1, (len(regs), len(qs)))
    chk("执行单状态 pending（有 owner，不该 blocked）", r and r["status"] == "pending", r and r.get("status"))

    print("[三阶] 负控")
    r2 = exec_task.spawn(reg, c, "A", "总裁", "2026-12-04T17:02:00+08:00", q)
    chk("同卡同选项再裁 ⇒ 幂等（dup，不新增）", r2 and r2.get("dup") is True and r2["id"] == r["id"], r2)
    regs2 = [x for x in open(reg, encoding="utf-8") if x.strip()]
    chk("registry 仍只有 1 行", len(regs2) == 1, len(regs2))
    r3 = exec_task.spawn(reg, c, "B", "总裁", "2026-12-04T17:03:00+08:00", q)
    chk("同卡不同选项 ⇒ 允许新建（B 是另一份活）", r3 and not r3.get("dup") and r3["id"] != r["id"], r3 and r3.get("id"))
    shutil.rmtree(d, ignore_errors=True)

    # 生产口径（只报数）
    miss = tot = 0
    try:
        for line in open(os.path.join(ROOT, "data/task-registry.jsonl"), encoding="utf-8", errors="replace"):
            if '"DEC-RULING"' not in line:
                continue
            try:
                t = json.loads(line)
            except Exception:
                continue
            if t.get("status") not in ("pending",):
                continue
            tot += 1
            if (t.get("owner_seat") or "owner_unresolved") == "owner_unresolved":
                miss += 1
    except OSError:
        pass
    print("  生产口径：待裁卡 %d 张，其中 owner 缺失 %d 张（存量卡不会被回填，只作报告）" % (tot, miss))

    print()
    if FAILS:
        print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
        return 1
    print("结果：三阶全过（裁决必产执行单 / 幂等 / 驳回不建单 / 缺 owner 标红不丢活）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
