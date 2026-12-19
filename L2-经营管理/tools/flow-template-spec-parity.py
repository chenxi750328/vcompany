#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow-template-spec-parity.py —— 模板 ↔ 业务规范 对账（判据，三态 rc）

## 为什么必须有这一件

总裁 2026-12-05 11:41 纠正：
  「IPD 流程指南 类文档不是任务闭环确定性机制_V4.md，而是真正的 IPD 流程规范；
    任务闭环确定性机制_V4.md 是 WORKFLOW 的内部实现」

实测（本件第一次跑的证据）：`config/flow/templates.json` 的 8 个模板**全部锚在内部实现文档**
（`docs/04-ops/任务闭环确定性机制_V4.md#L279..L286`）。把 IPD-FULL 与业务规范比对：
    缺 5 道门：TR4A / TR6 / ADCP / GA / EOL
    顺序错 1 处：规范 TR1(order10) → CDCP(order20)；模板 CDCP(位置1) → TR1(位置2)
    混入实现活动：REV / BASELINE / DEV / TEST / ACCEPT_GATE / AUDIT_GATE
    IPD-LITE 5 个阶段全是实现词，一道门径都没有

⇒ 这等于「CTO 拿自己的实现文档当规范，再用它证明自己合规」——**同源自证**。
本件就是那条会红的读者：模板可以自己说合规，但不能自己说"门齐"。

## 三态 rc

  0 = 每个 IPD 模板的门径集/顺序/锚点都与业务规范一致
  1 = 有坏项（缺点名到门径/位置/锚点；**改前必然红就是它的用途**）
  2 = 读不到（spec 或 templates 缺文件 / 解析失败）—— 读不到 ≠ 一致

## 口径（每条都配一个它挡住的东西）

  · 门径集只比 **spec 里 kind=TR/DCP 的门径**，模板里多出来的实现活动不算坏项但**单独报**
    ⇒ 挡的是"把 DEV/TEST 当门径凑数"。
  · 顺序按 spec 的 `order` 单调：只比**模板里出现的门径**的相对次序
    ⇒ 挡的是"门都在、但 CDCP 跑到 TR1 前面"。
  · 锚点必须指向**规范层**（docs/ipd/…）；指向实现层即坏项
    ⇒ 挡的是"模板回指自己"。
  · 顺序错必须能独立被抓到（负控：门齐但两门互换 ⇒ 必须红），
    否则本件退化成"只查集合"，集合齐了顺序全乱也会绿。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_rc import declare  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = os.environ.get("IPD_SPEC") or os.path.join(ROOT, "data", "ipd-gate-spec.json")
TEMPLATES = os.environ.get("FLOW_TEMPLATES") or os.path.join(ROOT, "config", "flow", "templates.json")

# 规范层（业务）与实现层（workflow 内部）的路径前缀：锚点只能落在前者
SPEC_LAYER_PREFIXES = ("docs/ipd/",)
# 走 IPD 门径的模板（其余模板如 WO-FIX/PB-FLOW/GOV-CHANGE 不套 IPD 门径）
IPD_TEMPLATES = ("IPD-FULL", "IPD-LITE")


def load(path, what):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        print("⏸️ rc=2 不可判：%s 读不到（%s）—— 读不到 ≠ 一致" % (what, e))
        sys.exit(2)


def spec_gates(spec):
    """业务规范里的门径：按 order 排序，返回 [(id, order, stage, kind)]。"""
    out = []
    for g in spec.get("gates") or []:
        gid = str(g.get("id") or "").strip()
        if not gid:
            continue
        out.append((gid, int(g.get("order") or 0), str(g.get("stage") or ""), str(g.get("kind") or "")))
    out.sort(key=lambda x: x[1])
    return out


def covered_by(stage, gate_ids):
    """一个阶段覆盖哪些门径：显式 covers 优先；否则它自己就得是门径 id。

    ★ covers 是总裁 2026-12-04 裁定「允许 TR1/TR2/TR3 合并评审」的机读表达。
      没有 covers，合并节点会被当成"非门径活动"，导致 TR1/TR2/TR3 被误报为"缺门"——
      那是判据撒谎，不是模板缺门。
    """
    c = stage.get("covers")
    if isinstance(c, list) and c:
        return [x for x in c if x in gate_ids]
    sid = str(stage.get("id") or "")
    return [sid] if sid in gate_ids else []


def check_template(name, tpl, gates):
    """返回 (坏项, 备注)。坏项=必须红；备注=值得报但不算。"""
    bad, note = [], []
    stages = tpl.get("stages") or []
    gate_ids = [g[0] for g in gates]
    order = {g[0]: g[1] for g in gates}

    covered, seq = set(), []          # seq: [(min_order, [covered ids], stage_id)]
    for st in stages:
        cov = covered_by(st, gate_ids)
        if not cov:
            continue
        if len(cov) != len(set(cov)):
            bad.append("covers 里有重复门径：%s（%s）" % (cov, st.get("id")))
        overlap = [c for c in cov if c in covered]
        if overlap:
            bad.append("门径被两个阶段重复覆盖：%s（第二个是 %s）" % (overlap, st.get("id")))
        covered |= set(cov)
        seq.append((min(order[c] for c in cov), cov, str(st.get("id"))))

    missing = [g for g in gate_ids if g not in covered]
    if missing:
        bad.append("缺门径 %d 道：%s" % (len(missing), " / ".join(missing)))

    # 顺序：按「该阶段覆盖的门径里最小 order」单调不减
    for i in range(1, len(seq)):
        if seq[i][0] < seq[i - 1][0]:
            bad.append("顺序错：%s（order=%d）排在 %s（order=%d）之后"
                       % (seq[i][2], seq[i][0], seq[i - 1][2], seq[i - 1][0]))
            break

    doc = str(tpl.get("doc") or "")
    if not doc:
        bad.append("无规范锚点（doc 为空）—— 无从回溯它依据哪份规范")
    elif not any(doc.startswith(p) or ("/" + p) in doc for p in SPEC_LAYER_PREFIXES):
        bad.append("锚点指错层：doc=%s（必须指 docs/ipd/ 规范层；指实现层=同源自证）" % doc)

    merged = [s.get("id") for s in stages if s.get("covers")]
    if merged:
        note.append("合并评审节点 %d 个：%s（须保证交付件与出口判据不减，见规范 §3.1）"
                    % (len(merged), " / ".join(merged)))
    extra = [str(s.get("id")) for s in stages if not covered_by(s, gate_ids)]
    if extra:
        note.append("非门径阶段 %d 个（实现活动，允许但须声明来自实现层）：%s" % (len(extra), " / ".join(extra)))
    return bad, note


def main(argv=None):
    declare(uses=(0, 1, 2), note="spec/templates 读不到（读不到≠一致）")
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    spec = load(SPEC, "业务规范机读件 data/ipd-gate-spec.json")
    tpls = load(TEMPLATES, "模板 config/flow/templates.json")
    gates = spec_gates(spec)
    if not gates:
        print("⏸️ rc=2 不可判：规范里 0 道门径 —— 不能当成一致")
        return 2

    results, total_bad = [], 0
    for name in IPD_TEMPLATES:
        tpl = (tpls.get("templates") or {}).get(name)
        if not tpl:
            results.append({"template": name, "bad": ["模板不存在"], "note": []})
            total_bad += 1
            continue
        bad, note = check_template(name, tpl, gates)
        total_bad += len(bad)
        results.append({"template": name, "stages": len(tpl.get("stages") or []), "bad": bad, "note": note})

    if a.json:
        print(json.dumps({"spec_gates": [g[0] for g in gates], "results": results,
                          "rc": 1 if total_bad else 0}, ensure_ascii=False))
        return 1 if total_bad else 0

    print("=== 模板 ↔ 业务规范 对账 ===")
    print("【三格】规范门径 %d 道（%s）｜受检模板 %d 个｜坏项 %d"
          % (len(gates), " ".join(g[0] for g in gates), len(IPD_TEMPLATES), total_bad))
    for r in results:
        print("\n— %s（阶段 %d 个）" % (r["template"], r.get("stages", 0)))
        for b in r["bad"]:
            print("   ❌ " + b)
        for n in r["note"]:
            print("   · " + n)
        if not r["bad"]:
            print("   ✓ 门径集/顺序/锚点与规范一致")
    print("\n【结论】rc=%d%s" % (1 if total_bad else 0,
                               "（模板与业务规范不一致：修模板，不是改判据）" if total_bad else ""))
    return 1 if total_bad else 0


if __name__ == "__main__":
    sys.exit(main())
