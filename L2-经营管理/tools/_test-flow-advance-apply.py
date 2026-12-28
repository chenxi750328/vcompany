#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-flow-advance-apply.py —— flow-advance.py --advance 写动作的判据级自证

## 为什么单独测（不并进 _test-flow-advance.py）

旧件测的是**纯函数** next_actions（无 IO）。本件测的是**写动作**：真读台账、真追加行。
两者的失效能形式完全不同 —— 纯函数全绿而写动作写错，是同一类"表达式级对了、判据级没跑"。

## 三阶

  一阶 坏实现必红：夹具卡处于 LOCATE 且证据齐、已核验 ⇒ 必须推进到 FIX，且新行有 _advanced_from/_advance_sig。
  二阶 **同一份证据不能推第二段**（这是本件最关键的格）：同一夹具再跑一次 ⇒ 0 张推进。
       理由：证据是卡级字段，不设这格就"一次证据连跳五段"。
  三阶 负控：
       · 无核验人（verified_by_ag 空）⇒ 不推进（它该走 VERIFY，不是 DISPATCH）
       · 阶段不在模板里 ⇒ 不推进（不可判不许被推）
       · --apply 未给 ⇒ 台账字节数不变（只打印不写）
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flow-advance.py")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CELLS, FAILS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    print("  %s %s%s" % ("✓" if ok else "✗", name, ("  ← " + detail) if (detail and not ok) else ""))
    if not ok:
        FAILS.append(name)


def fixture(tmp):
    """造一个最小 FLOW + 三条挂接卡（分别：可推进 / 无核验 / 阶段不在模板）。"""
    reg = os.path.join(tmp, "reg.jsonl")
    rows = [
        {"id": "T-OK", "status": "in_progress", "stage": "LOCATE", "owner_seat": "chenxiaojiu",
         "deliverables": "定位结论：根因在 X"},
        {"id": "T-OK2", "status": "in_progress", "stage": "LOCATE", "owner_seat": "chenxiaojiu",
         "deliverables": "定位结论：根因在 X", "verified_by_ag": "chenfangse"},
        {"id": "T-NOVERIFY", "status": "in_progress", "stage": "LOCATE", "owner_seat": "chenxiaojiu",
         "deliverables": "定位结论：根因在 Y"},
        {"id": "T-BADSTAGE", "status": "in_progress", "stage": "不存在的阶段", "owner_seat": "chenxiaojiu",
         "deliverables": "x", "verified_by_ag": "chenfangse"},
    ]
    with open(reg, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    flows = os.path.join(tmp, "flows.jsonl")
    with open(flows, "w", encoding="utf-8") as f:
        f.write(json.dumps({"flow_id": "FLW-T", "template": "WO-FIX", "main_task": "T-OK"},
                           ensure_ascii=False) + "\n")
    members = os.path.join(tmp, "members.jsonl")
    with open(members, "w", encoding="utf-8") as f:
        for tid in ("T-OK", "T-OK2", "T-NOVERIFY", "T-BADSTAGE"):
            f.write(json.dumps({"flow_id": "FLW-T", "task_id": tid}, ensure_ascii=False) + "\n")
    return reg, flows, members


def run(reg, flows, members, *args):
    env = dict(os.environ, TASK_REGISTRY=reg, FLOW_FLOWS=flows, FLOW_MEMBERS=members)
    r = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, env=env, timeout=180)
    return r.returncode, r.stdout + r.stderr


def cells_of(reg, tid):
    return [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip() and json.loads(l).get("id") == tid]


def main():
    print("=== _test-flow-advance-apply · 阶段推进写动作 ===")
    tmp = tempfile.mkdtemp(prefix="fa-adv-")
    try:
        reg, flows, members = fixture(tmp)

        # 一阶：可推进的那张必须推进，并留痕
        before = os.path.getsize(reg)
        rc, out = run(reg, flows, members, "--advance", "--apply")
        rows = cells_of(reg, "T-OK2")
        last = rows[-1]
        cell("一阶 推进成功（T-OK2 stage=LOCATE → FIX）", last.get("stage") == "FIX", str(last.get("stage")))
        cell("一阶 留痕 _advanced_from=FIX 的上游", last.get("_advanced_from") == "LOCATE", str(last.get("_advanced_from")))
        cell("一阶 留痕 _advance_sig（可回指哪份证据）", bool(last.get("_advance_sig")), "无 sig")
        cell("一阶 append-only：历史行未被改（行数增加）", len(rows) >= 2 and os.path.getsize(reg) > before, "行数/字节没涨")

        # 二阶：同一份证据不许推第二段
        n_before = len(cells_of(reg, "T-OK2"))
        rc, out = run(reg, flows, members, "--advance", "--apply")
        n_after = len(cells_of(reg, "T-OK2"))
        cell("二阶 同一份证据不再推进（T-OK2 不变成 SELFTEST）",
             cells_of(reg, "T-OK2")[-1].get("stage") == "FIX", str(cells_of(reg, "T-OK2")[-1].get("stage")))
        cell("二阶 输出点名原因（同一份证据已推过）", "同一份证据" in out, out[-160:])
        cell("二阶 行数未增（幂等，未重复写）", n_after == n_before, "%d → %d" % (n_before, n_after))

        # 三阶 负控
        cell("三阶 负控 无核验人 ⇒ 不推进（该走 VERIFY）",
             cells_of(reg, "T-NOVERIFY")[-1].get("stage") == "LOCATE",
             str(cells_of(reg, "T-NOVERIFY")[-1].get("stage")))
        cell("三阶 负控 阶段不在模板 ⇒ 不推进",
             cells_of(reg, "T-BADSTAGE")[-1].get("stage") == "不存在的阶段",
             str(cells_of(reg, "T-BADSTAGE")[-1].get("stage")))
        # 只打印不写
        tmp2 = tempfile.mkdtemp(prefix="fa-dry-")
        reg2, flows2, members2 = fixture(tmp2)
        size2 = os.path.getsize(reg2)
        rc, out = run(reg2, flows2, members2, "--advance")
        cell("三阶 负控 未加 --apply ⇒ 台账字节不变", os.path.getsize(reg2) == size2, "文件被写了")
        cell("三阶 负控 未加 --apply ⇒ 输出明说要加 --apply", "加 --apply" in out, out[-160:])
        shutil.rmtree(tmp2, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n【结果】%d 项，红 %d" % (len(CELLS), len(FAILS)))
    if FAILS:
        print("【红项】" + " ｜ ".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
