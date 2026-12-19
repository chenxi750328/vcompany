#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-flow-template-spec-parity.py —— 模板↔规范对账判据的自证（真起进程读 rc）

## 三阶（缺一阶就是弱判据）

  一阶 坏实现必红：
     · 夹具缺一道门（TR6）⇒ rc=1 且点名 TR6
     · 夹具锚点指实现层 ⇒ rc=1 且点名"指错层"
  二阶 **顺序错的独立鉴别力**（本件最容易退化成"只查集合"的地方）：
     · 门齐但 TR1 与 CDCP 互换 ⇒ rc=1 且报"顺序错"
       若这一格不红，本件就只是集合比对，项目把门全摆进去、顺序全乱也会绿。
  三阶 负控：
     · 门齐顺序对锚点对 ⇒ rc=0（证明红不是常量）
     · spec 读不到 ⇒ rc=2（**不是 0**：读不到≠一致）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flow-template-spec-parity.py")
CELLS, FAILS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    print("  %s %s%s" % ("✓" if ok else "✗", name, ("  ← " + detail) if (detail and not ok) else ""))
    if not ok:
        FAILS.append(name)


GATES = [("TR1", 10), ("CDCP", 20), ("TR2", 30), ("TR3", 40), ("PDCP", 50),
         ("TR4", 60), ("TR4A", 70), ("TR5", 80), ("TR6", 90), ("ADCP", 100),
         ("GA", 110), ("EOL", 120)]


def fixture(tmp, gate_order, doc, stage_pad=()):
    """造 spec + templates 夹具。gate_order=模板里门径的排列（可换序/缺项）。"""
    spec = {"version": "t", "gates": [{"id": g, "order": o, "stage": "S", "kind": "TR"}
                                      for g, o in GATES]}
    stages = [{"id": g} for g in gate_order] + [{"id": s} for s in stage_pad]
    tpls = {"meta": {}, "templates": {n: {"stages": stages, "doc": doc}
                                      for n in ("IPD-FULL", "IPD-LITE")}}
    sp, tp = os.path.join(tmp, "spec.json"), os.path.join(tmp, "tpl.json")
    json.dump(spec, open(sp, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(tpls, open(tp, "w", encoding="utf-8"), ensure_ascii=False)
    return sp, tp


def run(sp, tp, *args):
    env = dict(os.environ, IPD_SPEC=sp, FLOW_TEMPLATES=tp)
    r = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, env=env, timeout=120)
    return r.returncode, r.stdout + r.stderr


ALL = [g for g, _ in GATES]
GOOD_DOC = "docs/ipd/IPD全生命周期门径规范_V1.md#L279"
BAD_DOC = "docs/04-ops/任务闭环确定性机制_V4.md#L279"


def main():
    print("=== _test-flow-template-spec-parity · 模板↔业务规范对账 ===")
    tmp = tempfile.mkdtemp(prefix="parity-")

    # 一阶：缺门 ⇒ 红且点名
    sp, tp = fixture(tmp, [g for g in ALL if g != "TR6"], GOOD_DOC)
    rc, out = run(sp, tp)
    cell("一阶 缺一道门 ⇒ rc=1", rc == 1, "rc=%d" % rc)
    cell("一阶 点名缺的是 TR6", "缺门径" in out and "TR6" in out, out[-240:])

    # 一阶：锚点指实现层 ⇒ 红
    sp, tp = fixture(tmp, ALL, BAD_DOC)
    rc, out = run(sp, tp)
    cell("一阶 锚点指实现层 ⇒ rc=1", rc == 1, "rc=%d" % rc)
    cell("一阶 点名『指错层』并指出实现层文档", "指错层" in out and "任务闭环确定性机制_V4" in out, out[-240:])

    # 二阶：门齐但顺序互换 ⇒ 必须红（独立鉴别力）
    swap = list(ALL)
    i, j = swap.index("TR1"), swap.index("CDCP")
    swap[i], swap[j] = swap[j], swap[i]
    sp, tp = fixture(tmp, swap, GOOD_DOC)
    rc, out = run(sp, tp)
    cell("二阶 门齐但 TR1/CDCP 互换 ⇒ rc=1", rc == 1, "rc=%d（判据退化成只查集合）" % rc)
    cell("二阶 报『顺序错』而非『缺门径』", "顺序错" in out, out[-240:])

    # 三阶 负控：全对齐 ⇒ 绿
    sp, tp = fixture(tmp, ALL, GOOD_DOC, stage_pad=("DEV", "TEST"))
    rc, out = run(sp, tp)
    cell("三阶 负控 门齐+顺序对+锚点对 ⇒ rc=0（红不是常量）", rc == 0, "rc=%d" % rc)
    cell("三阶 非门径阶段单独报（不当坏项）", "非门径阶段" in out, out[-240:])

    # 三阶 负控：spec 读不到 ⇒ 2
    rc, out = run(os.path.join(tmp, "不存在.json"), tp)
    cell("三阶 负控 spec 读不到 ⇒ rc=2（读不到≠一致）", rc == 2, "rc=%d" % rc)

    # 二阶 真实件：**只断言可算与"红必须说清哪类"**，不冻结"今天必定红"
    # ★ 教训（同日上午已踩过一次）：判据里写"真件当下为红"，修好模板那天就是判据坏的那天。
    #   判据不许把"待修的缺陷"当永久事实。
    r = subprocess.run([sys.executable, TOOL], capture_output=True, text=True, timeout=120)
    cell("二阶 真件可算（rc∈{0,1}，不许 2）", r.returncode in (0, 1), "rc=%d" % r.returncode)
    if r.returncode == 1:
        cell("二阶 真件为红时必须点名具体类别（缺门/顺序/锚点）",
             any(k in r.stdout for k in ("缺门径", "顺序错", "指错层")), r.stdout[-300:])
    else:
        cell("二阶 真件为绿时须打出『一致』字样（防静默绿）", "一致" in r.stdout, r.stdout[-200:])

    print("\n【结果】%d 项，红 %d" % (len(CELLS), len(FAILS)))
    if FAILS:
        print("【红项】" + " ｜ ".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
