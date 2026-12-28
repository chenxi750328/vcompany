#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ipdgate.py —— IPD 门径的展开与校验（唯一实现，页面与判据共用）。

口径（总裁 2026-12-04 15:48 裁定）：
  · 骨架 = 业界 IPD 六阶段 + 12 门（DCP 与 TR 分列，另有 GA / EOL）；
  · 公司裁剪只有一种：允许 TR1/TR2/TR3 **合并评审**——合并只减会议次数与串行等待，
    **交付件与出口判据一件/一条都不减**；不许把 PDCP 挪到 TR1 之前/之后；
  · 每项目展示自己的裁剪状态（未申请 = FULL 全量）。
真源：data/ipd-gate-spec.json；人读：docs/ipd/IPD全生命周期门径规范_V1.md。
"""
from __future__ import annotations

KINDS = {"DCP", "TR", "GA", "EOL"}
STAGES = ["概念", "计划", "开发", "验证", "发布", "生命周期管理"]
MERGE_ALLOWED = [{"TR1", "TR2", "TR3"}]
EXEMPT_ALLOWED = {"TR4A"}          # 软件项目无试产，可声明不适用；其他不得随便免


def expand(spec, pid):
    """按项目展开门径 → (gates, tailoring, summary)。"""
    gates = spec.get("gates") or []
    pj = (spec.get("projects") or {}).get(pid) or {}
    tw = pj.get("tailoring") or {"mode": "FULL", "merged": [], "exempt": [],
                                 "basis": "未申请裁剪（全量门径）", "approved_by": "—", "approved_at": "—"}
    st = pj.get("status") or {}
    merged = [x for x in (tw.get("merged") or []) if x in ("TR1", "TR2", "TR3")]
    exempt = tw.get("exempt") or []
    by_id = {g["id"]: g for g in gates}
    out = []
    for g in gates:
        gid = g["id"]
        if gid in exempt:
            continue
        row = dict(g)
        row["status"] = (st.get(gid) or {}).get("status") or "not_started"
        row["status_basis"] = (st.get(gid) or {}).get("basis", "")
        row["decided_at"] = (st.get(gid) or {}).get("decided_at", "")
        row["merged_from"] = [gid]
        out.append(row)
    if len(merged) >= 2:
        first = min(merged, key=lambda x: by_id[x]["order"])
        deliv, exits, focus = [], [], []
        for mid in merged:
            mg = by_id[mid]
            for d in mg["deliverables"]:
                deliv.append(dict(d, **{"from": mid}))
            for e in mg["exit"]:
                exits.append({"criterion": e, "from": mid})
            focus.extend(mg["focus"])
        stat = [st.get(m, {}).get("status") or "not_started" for m in merged]
        agg = ("done" if all(x == "done" for x in stat)
               else "blocked" if "blocked" in stat
               else "in_progress" if any(x in ("done", "in_progress", "partial") for x in stat)
               else "not_started")
        row = {"id": "+".join(merged), "kind": "TR", "stage": by_id[first]["stage"],
               "order": by_id[first]["order"], "owner": by_id[first]["owner"],
               "focus": sorted(set(focus)), "deliverables": deliv,
               "exit": [x["criterion"] for x in exits], "exit_from": exits,
               "template": [], "merged_from": merged, "status": agg,
               "status_basis": "合并评审（%s）；交付件 %d 件、出口判据 %d 条均未减"
                               % ("+".join(merged), len(deliv), len(exits)),
               "decided_at": ""}
        out = [r for r in out if r["id"] not in merged] + [row]
        out.sort(key=lambda r: r["order"])
    summary = {"total": len(out), "merged": ("+".join(merged) if len(merged) >= 2 else "")}
    for k in ("done", "in_progress", "partial", "blocked", "not_started"):
        summary[k] = sum(1 for r in out if r.get("status") == k)
    return out, tw, summary


def validate(spec):
    """返回 problems[]（空 = 合规）。判据只认机读字段，不认散文。"""
    p = []
    gates = spec.get("gates") or []
    if not gates:
        return ["E_NO_GATES:门径为空"]
    ids = [g.get("id") for g in gates]
    if len(set(ids)) != len(ids):
        p.append("E_DUP_GATE:门径 id 重复 %s" % ids)
    for g in gates:
        gid = g.get("id") or "?"
        if g.get("kind") not in KINDS:
            p.append("E_KIND:%s kind=%r 不在 %s" % (gid, g.get("kind"), sorted(KINDS)))
        if g.get("stage") not in STAGES:
            p.append("E_STAGE:%s stage=%r 不在六阶段 %s" % (gid, g.get("stage"), STAGES))
        for f in ("focus", "deliverables", "exit", "template"):
            if not (g.get(f) or []):
                p.append("E_EMPTY:%s %s 为空" % (gid, f))
        if not g.get("owner"):
            p.append("E_NO_OWNER:%s 无决策/评审主体" % gid)
        for d in g.get("deliverables") or []:
            if not d.get("name"):
                p.append("E_DELIV_NAME:%s 交付件缺 name" % gid)
            if d.get("source") not in ("本公司", "业界"):
                p.append("E_DELIV_SOURCE:%s 交付件 %r source=%r" % (gid, d.get("name"), d.get("source")))
        if g.get("id") == "TR1":
            comp = [d for d in (g.get("deliverables") or []) if "竞品对比" in (d.get("name") or "")]
            if not comp:
                p.append("E_TR1_NO_COMPETITOR:TR1 缺「竞品对比」（总裁 2026-12-04 裁定强制）")
            elif not all(d.get("mandatory") for d in comp):
                p.append("E_TR1_COMPETITOR_OPTIONAL:TR1 竞品对比被标成可选（裁定为强制）")
            if not any("竞品对比" in c for c in (g.get("exit") or [])):
                p.append("E_TR1_COMPETITOR_NO_EXIT:TR1 出口判据里没有竞品对比的验收口径")
        if g.get("id") == "TR4A" and (g.get("software_default") or "") and "N/A" not in g["software_default"]:
            p.append("E_TR4A_NO_NA:TR4A 未写明允许声明 N/A（总裁 2026-12-04 裁定）")
        if "targetVersion" in g:
            p.append("E_TARGET_VERSION:%s 仍绑版本号（旧口径已废）" % gid)
        if g.get("kind") == "DCP" and not any("决策" in t or "IPMT" in (g.get("owner") or "")
                                              for t in (g.get("template") or [])) and "IPMT" not in (g.get("owner") or ""):
            p.append("E_DCP_NO_DECIDER:%s 决策评审点无 IPMT/决策主体" % gid)
    got_stages = {g.get("stage") for g in gates}
    missing_stage = [s for s in STAGES if s not in got_stages]
    if missing_stage:
        p.append("E_STAGE_COVERAGE:六阶段未覆盖 %s" % missing_stage)
    if not any(g.get("kind") == "DCP" for g in gates):
        p.append("E_NO_DCP:无任何决策评审点")
    if not any(g.get("kind") == "TR" for g in gates):
        p.append("E_NO_TR:无任何技术评审点")
    rules = spec.get("rules") or {}
    if rules.get("tailoring_apply_at", "").split("（")[0] != "CDCP":
        p.append("E_RULES_APPLY_AT:rules.tailoring_apply_at 不是 CDCP ⇒ 裁剪申请时点含糊")
    if rules.get("tr4a_na_allowed") is not True:
        p.append("E_RULES_TR4A:rules.tr4a_na_allowed 必须为 true（软件项目无试产）")
    if rules.get("tr1_competitor_mandatory") is not True:
        p.append("E_RULES_COMPETITOR:rules.tr1_competitor_mandatory 必须为 true")
    for pid, pj in (spec.get("projects") or {}).items():
        tw = pj.get("tailoring") or {}
        mode = tw.get("mode") or "FULL"
        merged = tw.get("merged") or []
        exempt = tw.get("exempt") or []
        for f in ("applied", "applied_at", "declared_at"):
            if f not in tw:
                p.append("E_TW_UNDECLARED:%s tailoring 缺 %s（立项时申请，未申请也要显式写 false/null/立项未填）" % (pid, f))
        if mode not in ("FULL", "LITE"):
            p.append("E_TW_MODE:%s mode=%r" % (pid, mode))
        if mode == "LITE" and len(merged) < 2:
            p.append("E_TW_LITE_EMPTY:%s 声明 LITE 但 merged<2 ⇒ 合并了个寂寞" % pid)
        if mode == "FULL" and merged:
            p.append("E_TW_FULL_MERGED:%s 声明 FULL 却给了 merged" % pid)
        if merged and set(merged) not in [set(x) for x in MERGE_ALLOWED]:
            p.append("E_TW_MERGE_SET:%s merged=%s 不在允许组合" % (pid, merged))
        for x in exempt:
            if x not in EXEMPT_ALLOWED:
                p.append("E_TW_EXEMPT:%s exempt 含不许免的门 %s" % (pid, x))
            if not tw.get("basis"):
                p.append("E_TW_EXEMPT_NOBASE:%s exempt 无理由" % pid)
        # 合并后必须仍然覆盖被合并门的全部交付件与判据（这条是本次裁定的核心）
        if len(merged) >= 2:
            gs, _, _ = expand(spec, pid)
            row = next((r for r in gs if r["id"] == "+".join(merged)), None)
            if row is None:
                p.append("E_MERGE_MISSING:%s 合并行未生成" % pid)
            else:
                want_d = sum(len(g["deliverables"]) for g in gates if g["id"] in merged)
                want_e = sum(len(g["exit"]) for g in gates if g["id"] in merged)
                if len(row["deliverables"]) != want_d:
                    p.append("E_MERGE_DROPPED_DELIV:%s 合并后交付件 %d ≠ %d（丢了）"
                             % (pid, len(row["deliverables"]), want_d))
                if len(row["exit"]) != want_e:
                    p.append("E_MERGE_DROPPED_EXIT:%s 合并后出口判据 %d ≠ %d（丢了）"
                             % (pid, len(row["exit"]), want_e))
    return p
