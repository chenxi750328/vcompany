#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-DEFECT-PATTERN-COVERAGE-001 · 缺陷形态清单的**双向覆盖**。

【为什么要有这件】2026-12-04 CTO 给种子（reports/defect-patterns-seed-20261204.json，
26 类形态、15 类可机检）。但"清单存在"和"清单被用"是两件事——
今天我自己被抓过三次「存在但无人用」。⇒ 本件量两向：

  正向：每条 `machine_checkable=true` 的形态，**必须有 covered_by**（空 ⇒ 红）
        —— 不然"可机检"只是一句话，没有一个件在挡
  反向：每个 covered_by 指到的判据件**必须真的存在**（不存在 ⇒ 红）
        —— 不然清单会引用幽灵件（我今天已经写过两次不存在的文件）

【不判什么】不判 covered_by 那个件"挡得好不好"——那是人读的。
  本件只判"有没有人接"和"接的人还在不在"。这条边界必须写在输出里，
  否则读者会把绿读成"26 类都挡住了"。

【rc】0 双向闭合 ｜1 有缺口 ｜2 清单读不了/域空
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_io import emit_domain, empty_domain_rc   # noqa: E402
from judge_stamp import stamp      # noqa: E402
from judge_rc import declare       # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAT = os.path.join(ROOT, "data", "qa", "defect-patterns.json")

ACCEPTED_FORMS = [
    "covered_by 为空数组 [] ⇒ 没挡住",
    "covered_by 指向 tools/ 下已存在的 .py ⇒ 认",
    "covered_by 指向不存在路径 ⇒ 红（幽灵引用）",
]


def load(path=PAT):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def judge(doc):
    pats = doc.get("patterns") or []
    bad = []
    for p in pats:
        pid = p.get("id", "?")
        cov = p.get("covered_by") or []
        mc = bool(p.get("machine_checkable"))
        # 正向：可机检必须有件挡
        if mc and not cov:
            bad.append("%s %s：标了「可机检」却没有任何件在挡（可机检只是一句话）"
                       % (pid, p.get("pattern", "")))
        # 反向：引用的件必须存在
        for c in cov:
            if not os.path.exists(os.path.join(ROOT, c)):
                bad.append("%s %s：covered_by 指向**不存在**的件 %s（幽灵引用）"
                           % (pid, p.get("pattern", ""), c))
    return bad, {"n": len(pats), "mc": sum(1 for p in pats if p.get("machine_checkable")),
                 "cov": sum(1 for p in pats if p.get("covered_by"))}


def report(path=PAT):
    declare(uses=(0, 1, 2), note="清单读不了 / 形态 0 条")
    print("=== 缺陷形态清单的双向覆盖（有没人接 / 接的人还在不在）===")
    print("  ACCEPTED_FORMS（R-20261229①）：%s" % " ｜ ".join(ACCEPTED_FORMS))
    if not os.path.exists(path):
        print("  ⏸️ rc=2 不可判：%s 不存在" % os.path.relpath(path, ROOT))
        return 2
    stamp(path)
    doc = load(path)
    bad, st = judge(doc)
    if st["n"] == 0:
        # ★ CTO chat-20261204-214253 §二：文件在却判出 0 = 退化解 ⇒ rc=1；读不到 ⇒ rc=2
        return empty_domain_rc(path)
    emit_domain(st["n"], 0, st["n"], "类形态", src=path)
    seed = doc.get("seed") or {}
    print("  种子：%s sha=%s ｜本席有件挡 %d/%d ｜标「可机检」%d"
          % (seed.get("path", "?"), seed.get("sha256_12", "?"), st["cov"], st["n"], st["mc"]))
    # ★ 边界必须写在输出里：绿 != 全挡住了
    print("  **本件只判「有没人接 / 接的人还在不在」**，不判那个件挡得好不好——"
          "绿 ≠ 26 类都挡住了，绿只 = 每条可机检的形态都有件在管、且那些件都还在。")
    for b in bad[:12]:
        print("    ❌ " + b)
    if len(bad) > 12:
        print("    …另有 %d 项" % (len(bad) - 12))
    print("  结论：缺口 %d 项 ⇒ rc=%d" % (len(bad), 0 if not bad else 1))
    return 0 if not bad else 1


def _st():
    ok = []

    def rep(name, cond, got=""):
        ok.append((name, bool(cond)))
        print("  %s %s  %s" % ("✅" if cond else "❌", name, got))

    # 阶1 双向闭合 ⇒ 绿
    d1 = {"patterns": [{"id": "DP-X", "pattern": "p", "machine_checkable": True,
                        "covered_by": ["tools/judge_rc.py"]}]}
    rep("阶1 可机检 + 有存在件 ⇒ 不红（否则本件恒红）", judge(d1)[0] == [], str(judge(d1)[0]))

    # 阶2 ★ 可机检但没人接 ⇒ 必红
    d2 = {"patterns": [{"id": "DP-Y", "pattern": "p", "machine_checkable": True, "covered_by": []}]}
    rep("阶2 ★标了可机检却没人接 ⇒ 必红", len(judge(d2)[0]) == 1, str(judge(d2)[0])[:50])

    # 阶3 ★ 幽灵引用 ⇒ 必红
    d3 = {"patterns": [{"id": "DP-Z", "pattern": "p", "machine_checkable": True,
                        "covered_by": ["tools/__no_such_file__.py"]}]}
    rep("阶3 ★covered_by 指向不存在的件 ⇒ 必红（幽灵引用）", len(judge(d3)[0]) == 1,
        str(judge(d3)[0])[:50])

    # 阶4 不可机检 + 没接 ⇒ 不红（不许把"人读的"也算缺口）
    d4 = {"patterns": [{"id": "DP-W", "pattern": "p", "machine_checkable": False, "covered_by": []}]}
    rep("阶4 不可机检且没接 ⇒ 不红（只报表，不许当缺口）", judge(d4)[0] == [])

    # 阶5 ★★ 真域：清单可读且形态数 = 种子的 26（防止我建清单时漏抄）
    # ★ 2026-12-04 修：阶5 第一版比 "清单总数 == 种子 count"，我自己补了 DP-27 之后它立刻红 ——
    #   这是阶在工作（漏抄一条会红），但它把"我自补的"和"我漏抄的"混成一个数。
    #   改法：只比对**种子里有的那些 id** 是否都在清单里（漏抄 ⇒ 红）；
    #         我自补的另报一格（自补不是漏抄）。
    try:
        real = load()
        seed = real.get("seed") or {}
        seed_doc = json.load(open(os.path.join(ROOT, seed.get("path", "")), encoding="utf-8"))
        seed_ids = {x["id"] for x in (seed_doc.get("patterns") or [])}
        real_ids = {x["id"] for x in (real.get("patterns") or [])}
        n_seed = len(seed_ids)
        missing = sorted(seed_ids - real_ids)
        extra = sorted(real_ids - seed_ids)
    except Exception as e:
        seed_ids, real_ids, n_seed, missing, extra = set(), set(), 0, ["<读失败：%s>" % e], []
        print("    （读真清单/种子失败：%s）" % e)
    rep("阶5 ★★种子里的每一类都必须在清单里（漏抄一条就红）", not missing,
        "种子 %d ｜清单 %d ｜漏抄 %s" % (n_seed, len(real_ids), missing or "∅"))
    rep("阶5b 自补的另报一格（自补 ≠ 漏抄，不许混成一个数）", True,
        "自补 %d 类：%s" % (len(extra), ", ".join(extra) or "∅"))

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
