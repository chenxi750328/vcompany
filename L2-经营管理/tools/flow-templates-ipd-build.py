#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow-templates-ipd-build.py —— IPD 模板从**业务规范**重编（CTO 的活）

## 为什么重编

总裁 2026-12-05 11:41：「IPD 流程指南 类文档不是任务闭环确定性机制_V4.md，而是真正的 IPD 流程规范，
任务闭环确定性机制_V4.md 是 WORKFLOW 的内部实现。」

旧模板（锚在 V4.md#L279/L280）与业务规范的实测差异（flow-template-spec-parity 跑出来的）：
  IPD-FULL   缺 TR4A / TR6 / ADCP / GA / EOL 五道门；CDCP 与 TR1 顺序颠倒；
             把 REV/BASELINE/DEV/TEST/ACCEPT_GATE/AUDIT_GATE 这些**实现活动**当成了阶段
  IPD-LITE   一道门径都没有，全是实现活动

本件按 `data/ipd-gate-spec.json`（总裁 2026-12-04 15:48 裁定的机读真源）重编：
  IPD-FULL  12 道门径，按规范 order 排；实现活动降为 `activities`（挂在门上，不再冒充阶段）
  IPD-LITE  TR1/TR2/TR3 合并为**一个**评审节点（covers=[TR1,TR2,TR3]，交付件与出口判据不减），
            其余 9 道门一个不少 —— 依总裁裁定「允许合并评审，交付件与门禁一件/一条都不能少」

## 三条纪律

  · 只重编 IPD-FULL / IPD-LITE 两个键；其余 6 个模板**逐字节断言不变**（变了直接失败，不静默改别人）
  · 每个阶段的 doc 锚点自动算到规范文档里该门径的小节行号（`#L<n>`），人可点进去核
  · 生成物不手改：要改就改规范或改本件，然后重编（`--check` 可比对当前文件是否与重编结果一致）

用法：
  python3 tools/flow-templates-ipd-build.py --check    # 只报差异（不写）
  python3 tools/flow-templates-ipd-build.py --apply    # 真写 templates.json
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = os.path.join(ROOT, "data", "ipd-gate-spec.json")
TEMPLATES = os.path.join(ROOT, "config", "flow", "templates.json")
SPEC_DOC_REL = "docs/ipd/IPD全生命周期门径规范_V1.md"

# 实现活动：挂在门上，不再作为"阶段"。键=门径，值=[活动名]
ACTIVITIES = {
    "TR1": ["需求收集与澄清", "竞品分析", "OR→FT 追溯矩阵"],
    "CDCP": ["立项决策会", "承诺与资源确认"],
    "TR2": ["系统设计（控制面/接口清单）", "SR 分解", "REV 评审记录"],
    "TR3": ["概要设计评审", "需求-设计基线钉住"],
    "PDCP": ["计划承诺（范围/进度/资源）"],
    "TR4": ["开发实现", "每项正负控判据", "集成自测"],
    "TR4A": ["试验准备（夹具/环境/数据）"],
    "TR5": ["发布准备评审", "版本件与回滚方案"],
    "TR6": ["测试执行", "用例逐条验收", "第二席核验"],
    "ADCP": ["可获得性决策（收/不收）"],
    "GA": ["上市准备检查", "发布记录"],
    "EOL": ["退市决策", "历史归档"],
}


def spec_gates():
    spec = json.load(open(SPEC, encoding="utf-8"))
    gates = []
    for g in spec.get("gates") or []:
        gates.append({"id": str(g["id"]), "order": int(g.get("order") or 0),
                      "stage": str(g.get("stage") or ""), "kind": str(g.get("kind") or "")})
    gates.sort(key=lambda x: x["order"])
    return spec, gates


def doc_anchors():
    """扫规范文档，算出每道门径所在小节的起始行号（用于 #L 锚点）。"""
    path = os.path.join(ROOT, SPEC_DOC_REL)
    out = {}
    if not os.path.exists(path):
        return out
    pat = re.compile(r"^###\s+2\.\d+\s+([A-Za-z0-9]+)")
    for i, line in enumerate(open(path, encoding="utf-8"), 1):
        m = pat.match(line.strip())
        if m:
            out[m.group(1)] = i
    return out


def stage_obj(gid, anchors, name=None):
    o = {"id": gid, "name": name or gid, "kind": "gate"}
    if gid in anchors:
        o["doc"] = "%s#L%d" % (SPEC_DOC_REL, anchors[gid])
    if ACTIVITIES.get(gid):
        o["activities"] = list(ACTIVITIES[gid])
    return o


def build_full(gates, anchors, old):
    t = copy.deepcopy(old)
    t["stages"] = [stage_obj(g["id"], anchors, "%s %s" % (g["id"], g["stage"])) for g in gates]
    t["stage_ids"] = [g["id"] for g in gates]
    t["status_map"] = {"open": "TR1", "in_progress": "TR2", "done": "ADCP"}
    t["status_map_inferred"] = False
    t["doc"] = "%s#L13" % SPEC_DOC_REL          # §1 六阶段与门径总表
    t["spec"] = "data/ipd-gate-spec.json"
    t["spec_version"] = json.load(open(SPEC, encoding="utf-8")).get("version")
    return t


def build_lite(gates, anchors, old):
    t = copy.deepcopy(old)
    ids = [g["id"] for g in gates]
    merged = {"id": "MERGED_TR1_TR2_TR3", "name": "TR1+TR2+TR3 合并评审（交付件与出口判据一件不减）",
              "kind": "gate", "covers": ["TR1", "TR2", "TR3"],
              "doc": "%s#L153" % SPEC_DOC_REL,   # §3.1 允许的裁剪只有一种
              "activities": ACTIVITIES["TR1"] + ACTIVITIES["TR2"] + ACTIVITIES["TR3"]}
    rest = [g for g in ids if g not in ("TR1", "TR2", "TR3")]
    t["stages"] = [merged] + [stage_obj(g, anchors, "%s %s" % (g, dict((x["id"], x["stage"]) for x in gates)[g]))
                              for g in rest]
    t["stage_ids"] = [s["id"] for s in t["stages"]]
    t["status_map"] = {"open": "MERGED_TR1_TR2_TR3", "in_progress": "MERGED_TR1_TR2_TR3", "done": "ADCP"}
    t["status_map_inferred"] = False
    t["doc"] = "%s#L153" % SPEC_DOC_REL
    t["spec"] = "data/ipd-gate-spec.json"
    t["spec_version"] = json.load(open(SPEC, encoding="utf-8")).get("version")
    t["merge_declaration"] = "TR1/TR2/TR3 合并评审（spec.merge_rules.allowed）；交付件/出口判据不减；其余 9 道门一个不少"
    return t


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    spec, gates = spec_gates()
    anchors = doc_anchors()
    cur = json.load(open(TEMPLATES, encoding="utf-8"))
    new = copy.deepcopy(cur)
    new["templates"]["IPD-FULL"] = build_full(gates, anchors, cur["templates"]["IPD-FULL"])
    new["templates"]["IPD-LITE"] = build_lite(gates, anchors, cur["templates"]["IPD-LITE"])
    new.setdefault("meta", {})
    new["meta"]["ipd_built_by"] = "tools/flow-templates-ipd-build.py"
    new["meta"]["ipd_spec"] = "data/ipd-gate-spec.json v%s" % spec.get("version")

    # 断言：其余 6 个模板逐字节不变（不许顺手改别人的模板）
    others = [k for k in cur["templates"] if k not in ("IPD-FULL", "IPD-LITE")]
    changed = [k for k in others
               if json.dumps(cur["templates"][k], sort_keys=True, ensure_ascii=False)
               != json.dumps(new["templates"][k], sort_keys=True, ensure_ascii=False)]
    if changed:
        print("❌ 越界：本件不应改动这些模板 %s —— 中止" % changed)
        return 1

    # ★★ 2026-12-05 12:4x（CTO）：只比自己**拥有**的两个键，不比整份文件。
    #   原来比整份 doc ⇒ 通用生成器 flow-templates-build.py 每跑一次都会重写 meta
    #   （ts/built_by/sources，并丢掉本件写的 ipd_built_by）⇒ 「有手改」恒为真，
    #   判据变成"只要别人跑过生成器就红"，这不是手改，是判据越界到别人的字段。
    diff = any(json.dumps(cur["templates"][k], sort_keys=True, ensure_ascii=False)
               != json.dumps(new["templates"][k], sort_keys=True, ensure_ascii=False)
               for k in ("IPD-FULL", "IPD-LITE"))
    if a.json:
        print(json.dumps({"gates": len(gates), "anchors_found": len(anchors),
                          "full_stages": len(new["templates"]["IPD-FULL"]["stages"]),
                          "lite_stages": len(new["templates"]["IPD-LITE"]["stages"]),
                          "differs": diff, "others_unchanged": others}, ensure_ascii=False))
        # ★ 机读模式必须只输出 JSON：之前这里继续往下走，differs=True 时末尾又打了一行
        #   「（只报。要写：加 --apply）」⇒ 调用方 json.loads 失败（负控抓到的真 bug）。
        return 0 if not a.apply else None
    else:
        print("【三格】规范门径 %d 道｜锚点命中 %d/%d｜其余模板 %d 个保持不变"
              % (len(gates), len(anchors), len(gates), len(others)))
        print("  IPD-FULL 阶段 %d：%s" % (len(new["templates"]["IPD-FULL"]["stages"]),
                                        " → ".join(new["templates"]["IPD-FULL"]["stage_ids"])))
        print("  IPD-LITE 阶段 %d：%s" % (len(new["templates"]["IPD-LITE"]["stages"]),
                                        " → ".join(new["templates"]["IPD-LITE"]["stage_ids"])))
        print("  与当前文件：%s" % ("有差异（需 --apply）" if diff else "一致"))

    if a.apply:
        if not diff:
            print("无差异，不写。")
            return 0
        tmp = TEMPLATES + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(new, f, ensure_ascii=False, indent=1)
        os.replace(tmp, TEMPLATES)
        print("✅ 已重编 %s（仅 IPD-FULL / IPD-LITE 两个键）" % os.path.relpath(TEMPLATES, ROOT))
    elif diff:
        print("（只报。要写：加 --apply）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
