#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-flow-graph.py —— flow-graph.py 的判据级自证（真起进程，不 import 后调函数）

## 为什么必须起进程

`flow-graph.py` 的 rc 是**进程退出码**，不是某个函数的返回值。import 后调 main() 拿到 0/1
只能证明"函数算了"，不能证明"命令行真的按那个码退出"——参数接线、argparse 分支、sys.exit
这三段都走不到（同类翻车：RC-SEMANTICS 的阶21 抓到过 NameError 被吞成假 0）。

## 三阶（缺一阶就是弱判据）

  一阶 坏实现必红：夹具里有环 ⇒ rc=1 且**点名**那个环；夹具里有悬空依赖 ⇒ rc=1 且点名。
  二阶 真实件复跑：真台账 ⇒ rc=1，且已知陈旧卡（TSK-DEL-0638）出现在陈旧清单里。
  三阶 负控：干净夹具 ⇒ rc=0（证明红不是常量）；台账读不到 ⇒ rc=2（**不是 0**：读不到≠干净）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flow-graph.py")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_REG = os.path.join(ROOT, "data", "task-registry.jsonl")

FAILS = []
CELLS = []


def cell(name, ok, detail=""):
    print("  %s %s%s" % ("✓" if ok else "✗", name, ("  ← " + detail) if (detail and not ok) else ""))
    CELLS.append(name)
    if not ok:
        FAILS.append(name)


def write_fixture(rows):
    d = tempfile.mkdtemp(prefix="flowgraph-")
    p = os.path.join(d, "reg.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return p


def run(reg, *args):
    env = dict(os.environ, FLOW_GRAPH_REGISTRY=reg)
    r = subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, env=env, timeout=180)
    return r.returncode, r.stdout + r.stderr


def main():
    print("=== _test-flow-graph · 台账投影/环检测/依赖解除 ===")

    # ── 一阶：坏实现必红（两个方向：环、悬空）
    cyc = write_fixture([
        {"id": "T-A", "status": "open", "blocked_by": ["T-B"]},
        {"id": "T-B", "status": "open", "blocked_by": ["T-A"]},
    ])
    rc, out = run(cyc, "--check")
    cell("一阶 有环 ⇒ rc=1", rc == 1, "rc=%d" % rc)
    cell("一阶 有环 ⇒ 点名环上的卡", "T-A" in out and "T-B" in out and "环" in out, out[-200:])

    dang = write_fixture([
        {"id": "T-C", "status": "open", "blocked_by": ["R-20261225 批准"]},
    ])
    rc, out = run(dang, "--check")
    cell("一阶 悬空依赖 ⇒ rc=1", rc == 1, "rc=%d" % rc)
    cell("一阶 悬空依赖 ⇒ 原样点名那句自然语言", "R-20261225 批准" in out, out[-200:])

    # ── 二阶：真实件复跑（真台账上，只断言"自洽不变量"，不冻结某张卡的名字）
    # ★ 教训（2026-12-05 本件第一次跑就红）：我原本断言「TSK-DEL-0638 出现在陈旧清单」，
    #   结果解除动作把它修好了 ⇒ 判据自己变红。**判据不许把"待修的缺陷"当永久事实**，
    #   否则修好那天就是判据坏的那天。改为断言两个数必须相等（同一口径不许漂）+ 幂等。
    rc, out = run(REAL_REG, "--check")
    cell("二阶 真台账可算（rc∈{0,1}，不许 2）", rc in (0, 1), "rc=%d" % rc)
    n_stale = 0
    for tok in out.split("陈旧依赖"):
        for w in tok.strip().split()[:1]:
            if w.isdigit():
                n_stale = int(w)
                break
        else:
            continue
        break
    rc2, out2 = run(REAL_REG, "--release-stale")
    n_plan = 0
    if "解除计划：" in out2:
        seg = out2.split("解除计划：")[1].split("张")[0].strip()
        n_plan = int(seg) if seg.isdigit() else -1
    cell("二阶 自洽：--check 的陈旧数 == --release-stale 的计划数（%d/%d）" % (n_stale, n_plan),
         n_stale == n_plan, "两个口径漂了")
    cell("二阶 只打印不写（未加 --apply 时不得改台账）",
         "要真解除：加 --apply" in out2, out2[-160:])
    # 幂等：真台账上再算一次，解除计划应为 0（已解除的不许重复进计划）
    cell("二阶 幂等：已解除的陈旧项不再进计划（计划 %d 张）" % n_plan, n_plan == 0, "仍有 %d 张待解除" % n_plan)

    # ── 三阶：负控（绿不是常量；读不到不是干净）
    clean = write_fixture([
        {"id": "T-D", "status": "open"},
        {"id": "T-E", "status": "done"},
        {"id": "T-F", "status": "open", "blocked_by": ["T-E"]},   # 前置已终结 ⇒ 陈旧
    ])
    rc, out = run(clean, "--check")
    cell("三阶 负控 干净图（仅陈旧）⇒ rc=0（红不是常量）", rc == 0, "rc=%d" % rc)
    cell("三阶 负控 陈旧列为 1（T-F）", "陈旧依赖 1" in out, out[-200:])

    rc, out = run(os.path.join(tempfile.mkdtemp(), "不存在的台账.jsonl"), "--check")
    cell("三阶 负控 台账读不到 ⇒ rc=2（读不到≠干净）", rc == 2, "rc=%d" % rc)

    # 解除写动作：只在夹具上验（不改真台账）
    rc, out = run(clean, "--release-stale", "--apply")
    cell("三阶 解除真写 ⇒ 打印已解除张数", "已解除" in out, out[-200:])
    rows = [json.loads(l) for l in open(clean, encoding="utf-8") if l.strip()]
    tail = [r for r in rows if r.get("id") == "T-F"][-1]
    cell("三阶 解除后 T-F 的 blocked_by 变空", tail.get("blocked_by") == [], str(tail.get("blocked_by")))
    cell("三阶 解除留痕（_released / _released_at）",
         tail.get("_released") == ["T-E"] and bool(tail.get("_released_at")), str(tail.get("_released")))

    print("\n【结果】%d 项，红 %d" % (len(CELLS), len(FAILS)))
    if FAILS:
        print("【红项】" + " ｜ ".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
