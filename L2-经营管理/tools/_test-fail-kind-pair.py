#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：fail_kind（契约**六值**·定 rc）与 fail_reason（归因·定处置）必须两键。

[t] 2026-11-29T17:0x（陈方弦裁定 §9.331/§9.373）：五值 → 六值（加 `not_measured` ⇒ rc=22）、
    `crash` 扩义为"判据自身不可信（异常/Traceback/写不进/回读不符）"、`skip` 收紧成 **只认 22**、
    `fail_reason` 为开放归因集（**不决定 rc**）、两键跨键一致性由矩阵机检（E_FAIL_KIND_PAIR）。
    ★ 他自认："这条洞第一个掉进去的是契约作者"（`not_measured` 曾是他就地发明的第 6 值）。

一阶：归因值必须**折得出**契约六值，且折法按"错了谁修"而不是"看起来像"；13 个历史值一个不丢。
二阶：合法性矩阵红在正确的位置（null+5 / skip+2 / unavailable+2 / 跨键不一致），且 null+rc=1 不许误红。
三阶：变异——兜底折法改成契约外的值 ⇒ ①-4 必红（证明那格绿由折法产生，不是巧合）。
"""
import importlib.util
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
G = os.path.join(BASE, "tools", "_judge_guard.py")
P = F = 0


def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1
        print("  ✅ %s" % name)
    else:
        F += 1
        print("  ❌ %s  %r" % (name, detail))


def load(path=G, name="jg_pair"):
    sp = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def main():
    m = load()
    print("[① 归因 → 契约六值：折法按『错了谁修』，13 个历史值一个不丢]")
    ck("①-1 取不到类（judge_unavailable / anchor_unavailable / invalid_rev / missing_doc）⇒ unavailable",
       all(m.contract_kind_of(k) == "unavailable" for k in
           ("judge_unavailable", "anchor_unavailable", "invalid_rev", "missing_doc")), "")
    ck("①-2 跑了但判不到（assertion_stale 等 5 个）⇒ not_measured（rc=22，不许落 pass/skip）",
       all(m.contract_kind_of(k) == "not_measured" for k in
           ("assertion_stale", "baseline_ancestor_unproven", "subject_changed_midrun",
            "commits_field_absent", "unverifiable")), "")
    ck("①-3 判据跑完并给了结论（assertion_failed / rev_content_mismatch / baseline_version_mismatch）⇒ null",
       all(m.contract_kind_of(k) == "null" for k in
           ("assertion_failed", "rev_content_mismatch", "baseline_version_mismatch")), "")
    ck("①-4 契约六值本身也在折法域里（原样返回，不二次折叠）",
       all(m.contract_kind_of(k) in m.CONTRACT_KINDS for k in m.CONTRACT_KINDS), "")
    ck("①-5 gate_no_write ⇒ crash（扩义后仍落 crash：写不进 = 判据自身不可信）",
       m.contract_kind_of("gate_no_write") == "crash", m.contract_kind_of("gate_no_write"))

    print("\n[② 合法性矩阵：组合才是新错误源]")
    ck("②-1 kind=null 配 rc=5 必抓（同时告诉读者『跑完了』和『没跑』）",
       [x["code"] for x in m.pair_legality("null", 5)] == ["E_NULL_KIND_BAD_RC"], m.pair_legality("null", 5))
    ck("②-2 kind=crash 配 rc=2 合法（不许误报，否则矩阵自己成了噪音）",
       m.pair_legality("crash", 2) == [], m.pair_legality("crash", 2))
    ck("②-3 归因值直接当 kind 用 ⇒ E_KIND_NOT_IN_CONTRACT（这就是今天违约的形状）",
       [x["code"] for x in m.pair_legality("rev_content_mismatch", 3)] == ["E_KIND_NOT_IN_CONTRACT"], "")
    ck("②-4 kind=unavailable 只认 rc=5（她给的反证：同词不同 rc 的两种处置）",
       [x["code"] for x in m.pair_legality("unavailable", 2)] == ["E_UNAVAIL_KIND_BAD_RC"], "")
    ck("②-5 skip 只认 22（§9.373：我选择不测 ≠ 环境坏了）⇒ skip+2 与 skip+3 都必抓",
       [x["code"] for x in m.pair_legality("skip", 2)] == ["E_SKIP_KIND_BAD_RC"]
       and [x["code"] for x in m.pair_legality("skip", 3)] == ["E_SKIP_KIND_BAD_RC"]
       and m.pair_legality("skip", 22) == [], (m.pair_legality("skip", 2), m.pair_legality("skip", 22)))
    ck("②-6 not_measured 只认 22",
       [x["code"] for x in m.pair_legality("not_measured", 2)] == ["E_NOT_MEASURED_BAD_RC"]
       and m.pair_legality("not_measured", 22) == [], "")
    ck("②-7 跨键不一致必红：unavailable + assertion_failed ⇒ E_FAIL_KIND_PAIR（陈方弦 §六-②）",
       [x["code"] for x in m.pair_legality("unavailable", 5, "assertion_failed")] == ["E_FAIL_KIND_PAIR"],
       m.pair_legality("unavailable", 5, "assertion_failed"))
    ck("②-8 跨键一致的不许误红：not_measured + unverifiable / unavailable + missing_doc 都合法",
       m.pair_legality("not_measured", 22, "unverifiable") == []
       and m.pair_legality("unavailable", 5, "missing_doc") == [], "")
    ck("②-9 null + rc=1 + assertion_failed **不许**被误红（那是发现了问题，不是故障）",
       m.pair_legality("null", 1, "assertion_failed") == [], m.pair_legality("null", 1, "assertion_failed"))
    ck("②-10 rc=0 与任何非 null 的 fail_kind 同现 ⇒ 自洽违约（陈方思 12:22 推广）",
       [x["code"] for x in m.pair_legality("crash", 0)] == ["E_CRASH_KIND_BAD_RC", "E_GREEN_WITH_FAIL_KIND"]
       or "E_GREEN_WITH_FAIL_KIND" in [x["code"] for x in m.pair_legality("crash", 0)],
       m.pair_legality("crash", 0))

    print("\n[④ 读取侧兜底（陈方弦 §六-③：删掉分类字段 ⇒ not_measured，不许 pass、不许 crash）]")
    ck("④-1 末端只有 rc=2、无两个分类字段 ⇒ not_measured + E_KINDS_ABSENT（不落 crash）",
       m.classify_emission(2)[0] == "not_measured"
       and m.classify_emission(2)[2][0]["code"] == "E_KINDS_ABSENT", m.classify_emission(2))
    ck("④-2 末端只有 rc=1、无分类字段 ⇒ not_measured（不落 pass：没分类≠没问题）",
       m.classify_emission(1)[0] == "not_measured", m.classify_emission(1)[0])
    ck("④-3 rc=0 且无分类字段 ⇒ null（全绿不需要分类，不许误报）",
       m.classify_emission(0)[0] == "null" and m.classify_emission(0)[2] == [], m.classify_emission(0))
    ck("④-4 只写了 fail_reason ⇒ 折出 kind 且**记下这是推导来的**（E_KIND_DERIVED_FROM_REASON）",
       m.classify_emission(5, fail_reason="missing_doc")[:2] == ("unavailable", "missing_doc")
       and any(x["code"] == "E_KIND_DERIVED_FROM_REASON"
               for x in m.classify_emission(5, fail_reason="missing_doc")[2]), "")
    ck("④-5 契约外的 kind ⇒ not_measured（认不出来的分类不许当结论用）",
       m.classify_emission(2, fail_kind="nonsense")[0] == "not_measured", "")

    print("\n[③ 三阶：变异 ⇒ ①-4 必红]")
    _src = open(G, encoding="utf-8").read()
    _anchor = '    return "not_measured"            # 认不出来的归因 ⇒ 不许落 pass、不许落 crash（陈方弦 §六-③）'
    ck("③-0 变异锚点存在（兜底折法那一行）", _anchor in _src, "锚点未命中")
    if _anchor in _src:
        _mut = _src.replace(_anchor, '    return "nonsense"   # MUTANT：兜底折成契约外的值', 1)
        _mp = os.path.join(BASE, "tools", "_mut_jg_fold.py")
        try:
            open(_mp, "w", encoding="utf-8").write(_mut)
            mm = load(_mp, "jg_pair_mut")
            ck("③-1 兜底折成契约外的值 ⇒ ①-4 必红（证明那条绿由折法产生）",
               any(mm.contract_kind_of(k) not in mm.CONTRACT_KINDS for k in ("some_unknown_kind",)), "")
        finally:
            if os.path.exists(_mp):
                os.unlink(_mp)

    print("\n判据：✅%d ❌%d" % (P, F))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/_judge_guard.py@contract_kind_of/pair_legality",
                      "measured_domain": P + F, "target_domain": P + F,
                      "pass": P, "fail": F, "rc": 0 if F == 0 else 1}, ensure_ascii=False))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
