#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-ipd-gates.py —— IPD 门径规范与页面展开的判据自证（R-20261211 三阶）。

总裁 2026-12-04 15:48 裁定：门禁按业界六阶段重写；裁剪=允许 TR1/TR2/TR3 合并，
交付件与出口判据一件/一条不减；每项目展示自己的裁剪状态；评审模板/交付件/出口判据进规范。

一阶 坏件必红（规范本身写坏了必须被抓住）：
  · 门 kind 不在 {DCP,TR,GA,EOL} ⇒ 红
  · 门缺交付件/出口判据/模板/主体 ⇒ 红
  · 门仍绑 targetVersion（旧口径） ⇒ 红
  · 交付件缺 source（分不清本公司/业界） ⇒ 红
  · 六阶段未覆盖、没有 DCP 或没有 TR ⇒ 红
二阶 好件必绿：
  · 真源 12 门、六阶段齐、DCP≥1 TR≥1
  · 5 个项目每个展开 12 门（FULL）
  · 每门交付件 ≥2 件、出口判据 ≥2 条（空门等于没门）
三阶 负控（判据不许放空 + 裁定的核心不许被绕过）：
  · LITE 合并 TR1/TR2/TR3：合并成 1 门、交付件 = 三者之和、判据 = 三者之和
  · 合并时删一件交付件 ⇒ 必须红（E_MERGE_DROPPED_DELIV）
  · 合并时删一条判据 ⇒ 必须红（E_MERGE_DROPPED_EXIT）
  · 声明 LITE 但 merged<2 ⇒ 红；声明 FULL 却给 merged ⇒ 红
  · 免 TR4A 允许，免 TR3 ⇒ 红
"""
from __future__ import annotations

import copy
import json
import sys

sys.path.insert(0, "/home/cx/dptest/reviews-site")
import ipdgate  # noqa: E402

SPEC_PATH = "/home/cx/dptest/data/ipd-gate-spec.json"
FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:260]) if not cond else ""))
    if not cond:
        FAILS.append(name)


def load():
    return json.load(open(SPEC_PATH, encoding="utf-8"))


def problems(spec):
    return ipdgate.validate(spec)


def has(p, code):
    return any(x.startswith(code) for x in p)


def main():
    spec = load()

    print("[一阶] 坏件必红：规范写坏了必须被抓住")
    s = copy.deepcopy(spec)
    s["gates"][0]["kind"] = "评审"                     # 旧写法：混成一个词
    chk("kind 不在闭集 ⇒ 红 E_KIND", has(problems(s), "E_KIND"), problems(s)[:3])

    s = copy.deepcopy(spec); s["gates"][0]["deliverables"] = []
    chk("门无交付件 ⇒ 红 E_EMPTY", has(problems(s), "E_EMPTY"), problems(s)[:3])

    s = copy.deepcopy(spec); s["gates"][0]["exit"] = []
    chk("门无出口判据 ⇒ 红 E_EMPTY", has(problems(s), "E_EMPTY"), problems(s)[:3])

    s = copy.deepcopy(spec); s["gates"][0]["targetVersion"] = "0.3.0"
    chk("门仍绑版本号 ⇒ 红 E_TARGET_VERSION", has(problems(s), "E_TARGET_VERSION"), problems(s)[:3])

    s = copy.deepcopy(spec); s["gates"][0]["deliverables"][0]["source"] = "?"
    chk("交付件 source 非法 ⇒ 红 E_DELIV_SOURCE", has(problems(s), "E_DELIV_SOURCE"), problems(s)[:3])

    s = copy.deepcopy(spec); s["gates"] = [g for g in s["gates"] if g["kind"] != "DCP"]
    chk("删光 DCP ⇒ 红 E_NO_DCP", has(problems(s), "E_NO_DCP"), problems(s)[:3])

    s = copy.deepcopy(spec); s["gates"] = [g for g in s["gates"] if g["stage"] != "生命周期管理"]
    chk("缺一个阶段 ⇒ 红 E_STAGE_COVERAGE", has(problems(s), "E_STAGE_COVERAGE"), problems(s)[:3])

    # 总裁 2026-12-04 16:00 三条裁定的负控
    s = copy.deepcopy(spec)
    for g in s["gates"]:
        if g["id"] == "TR1":
            g["deliverables"] = [d for d in g["deliverables"] if "竞品对比" not in d["name"]]
    chk("TR1 删掉竞品对比 ⇒ 红 E_TR1_NO_COMPETITOR", has(problems(s), "E_TR1_NO_COMPETITOR"), problems(s)[:3])

    s = copy.deepcopy(spec)
    for g in s["gates"]:
        if g["id"] == "TR1":
            for d in g["deliverables"]:
                if "竞品对比" in d["name"]:
                    d["mandatory"] = False
    chk("竞品对比被标成可选 ⇒ 红 E_TR1_COMPETITOR_OPTIONAL",
        has(problems(s), "E_TR1_COMPETITOR_OPTIONAL"), problems(s)[:3])

    s = copy.deepcopy(spec)
    s["rules"]["tr4a_na_allowed"] = False
    chk("rules 否认 TR4A 可 N/A ⇒ 红 E_RULES_TR4A", has(problems(s), "E_RULES_TR4A"), problems(s)[:3])

    s = copy.deepcopy(spec)
    s["rules"]["tailoring_apply_at"] = "PDCP"
    chk("裁剪申请时点写成 PDCP ⇒ 红 E_RULES_APPLY_AT", has(problems(s), "E_RULES_APPLY_AT"), problems(s)[:3])

    s = copy.deepcopy(spec)
    s["projects"]["smartag"]["tailoring"].pop("applied_at", None)
    chk("项目缺立项申请字段 ⇒ 红 E_TW_UNDECLARED", has(problems(s), "E_TW_UNDECLARED"), problems(s)[:3])

    s = copy.deepcopy(spec)
    s["rules"]["tr1_competitor_mandatory"] = False
    chk("rules 说竞品对比不强制 ⇒ 红 E_RULES_COMPETITOR", has(problems(s), "E_RULES_COMPETITOR"), problems(s)[:3])

    print("[二阶] 好件必绿：真源必须干净、覆盖六阶段、项目各自展开")
    chk("真源零问题", not problems(spec), problems(spec)[:5])
    ids = [g["id"] for g in spec["gates"]]
    chk("12 门齐（TR1/CDCP/TR2/TR3/PDCP/TR4/TR4A/TR5/TR6/ADCP/GA/EOL）",
        {"TR1", "CDCP", "TR2", "TR3", "PDCP", "TR4", "TR4A", "TR5", "TR6", "ADCP", "GA", "EOL"} <= set(ids), ids)
    chk("六阶段全覆盖", {g["stage"] for g in spec["gates"]} == set(ipdgate.STAGES),
        sorted({g["stage"] for g in spec["gates"]}))
    for g in spec["gates"]:
        chk("%s 交付件≥2" % g["id"], len(g["deliverables"]) >= 2, len(g["deliverables"]))
        chk("%s 出口判据≥2" % g["id"], len(g["exit"]) >= 2, len(g["exit"]))
    tr1 = next(g for g in spec["gates"] if g["id"] == "TR1")
    chk("TR1 竞品对比 = 必做且标【本公司】",
        any("竞品对比" in d["name"] and d["mandatory"] and d["source"] == "本公司"
            for d in tr1["deliverables"]), tr1["deliverables"])
    chk("TR1 出口判据含竞品对比", any("竞品对比" in c for c in tr1["exit"]), tr1["exit"])
    cdcp = next(g for g in spec["gates"] if g["id"] == "CDCP")
    chk("CDCP 有裁剪申请单交付件", any("裁剪申请单" in d["name"] for d in cdcp["deliverables"]),
        [d["name"] for d in cdcp["deliverables"]])
    chk("CDCP 出口判据含裁剪申请", any("裁剪申请" in c for c in cdcp["exit"]), cdcp["exit"])
    tr4a = next(g for g in spec["gates"] if g["id"] == "TR4A")
    chk("TR4A 写明允许 N/A", "N/A" in (tr4a.get("software_default") or ""), tr4a.get("software_default"))
    chk("项目裁剪三项字段齐", all(all(f in (pj.get("tailoring") or {}) for f in ("applied", "applied_at", "declared_at"))
                                  for pj in spec["projects"].values()))
    for pid in (spec.get("projects") or {}):
        gs, tw, sm = ipdgate.expand(spec, pid)
        chk("%s 展开 12 门（FULL 未申请裁剪）" % pid, len(gs) == 12, len(gs))
        chk("%s 有裁剪状态与依据" % pid, bool(tw.get("basis")), tw)

    print("[三阶] 负控：合并只减会议次数，交付件与判据一条都不许少")
    s = copy.deepcopy(spec)
    s["projects"]["smartag"]["tailoring"] = {"mode": "LITE", "merged": ["TR1", "TR2", "TR3"],
                                             "exempt": [], "basis": "单模块、≤3 SR、不动接口/基线",
                                             "approved_by": "总裁", "approved_at": "2026-12-05",
                                             "applied": True, "applied_at": "2026-12-05",
                                             "declared_at": "CDCP 裁剪申请单 v1"}
    chk("LITE 声明本身合规（不报错）", not [x for x in problems(s) if "smartag" in x],
        [x for x in problems(s) if "smartag" in x][:3])
    gs, tw, sm = ipdgate.expand(s, "smartag")
    mergedRow = next((r for r in gs if len(r["merged_from"]) > 1), None)
    wantD = sum(len(g["deliverables"]) for g in spec["gates"] if g["id"] in ("TR1", "TR2", "TR3"))
    wantE = sum(len(g["exit"]) for g in spec["gates"] if g["id"] in ("TR1", "TR2", "TR3"))
    chk("合并成一行且门数 12→10", mergedRow is not None and len(gs) == 10, (len(gs), mergedRow and mergedRow["id"]))
    chk("合并后交付件 = 三者之和（%d）" % wantD, mergedRow and len(mergedRow["deliverables"]) == wantD,
        mergedRow and len(mergedRow["deliverables"]))
    chk("合并后出口判据 = 三者之和（%d）" % wantE, mergedRow and len(mergedRow["exit"]) == wantE,
        mergedRow and len(mergedRow["exit"]))
    chk("每件交付件带来源标注 from", mergedRow and all(d.get("from") for d in mergedRow["deliverables"]))

    # 负控 A：合并逻辑被改成「丢一件交付件」⇒ validate 必须红
    real_expand = ipdgate.expand
    def drop_deliv(spec_, pid):
        gs_, tw_, sm_ = real_expand(spec_, pid)
        for r in gs_:
            if len(r.get("merged_from") or []) > 1 and r["deliverables"]:
                r["deliverables"] = r["deliverables"][:-1]
        return gs_, tw_, sm_
    ipdgate.expand = drop_deliv
    try:
        probs = ipdgate.validate(s)
        chk("合并丢一件交付件 ⇒ 红 E_MERGE_DROPPED_DELIV", has(probs, "E_MERGE_DROPPED_DELIV"), probs[:3])
    finally:
        ipdgate.expand = real_expand

    def drop_exit(spec_, pid):
        gs_, tw_, sm_ = real_expand(spec_, pid)
        for r in gs_:
            if len(r.get("merged_from") or []) > 1 and r["exit"]:
                r["exit"] = r["exit"][:-1]
        return gs_, tw_, sm_
    ipdgate.expand = drop_exit
    try:
        probs = ipdgate.validate(s)
        chk("合并丢一条判据 ⇒ 红 E_MERGE_DROPPED_EXIT", has(probs, "E_MERGE_DROPPED_EXIT"), probs[:3])
    finally:
        ipdgate.expand = real_expand

    s2 = copy.deepcopy(spec)
    s2["projects"]["vcompany"]["tailoring"] = {"mode": "LITE", "merged": ["TR1"], "basis": "x"}
    chk("声明 LITE 但 merged<2 ⇒ 红", has([x for x in problems(s2) if "vcompany" in x], "E_TW_LITE_EMPTY"))

    s3 = copy.deepcopy(spec)
    s3["projects"]["vcompany"]["tailoring"] = {"mode": "FULL", "merged": ["TR1", "TR2"], "basis": "x"}
    chk("声明 FULL 却给 merged ⇒ 红", has([x for x in problems(s3) if "vcompany" in x], "E_TW_FULL_MERGED"))

    s4 = copy.deepcopy(spec)
    s4["projects"]["vcompany"]["tailoring"] = {"mode": "FULL", "merged": [], "exempt": ["TR3"], "basis": "想省事"}
    chk("免掉 TR3（不在允许清单）⇒ 红", has([x for x in problems(s4) if "vcompany" in x], "E_TW_EXEMPT"))

    s5 = copy.deepcopy(spec)
    s5["projects"]["vcompany"]["tailoring"] = {"mode": "FULL", "merged": [], "exempt": ["TR4A"], "basis": "软件项目无试产"}
    chk("免 TR4A 且给了理由 ⇒ 不报（正向对照）",
        not [x for x in problems(s5) if x.startswith("E_TW_EXEMPT")], [x for x in problems(s5) if "EXEMPT" in x])

    print()
    if FAILS:
        print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
        return 1
    print("结果：三阶全过（坏件必红 / 12 门六阶段齐 / 合并只减会议次数，交付件与判据一条不少）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
