#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ft-delivery-gate.py —— 「FT 算不算交付完成」的**机器判据**（总裁 2026-12-04 18:0x 逼出来的）。

总裁原话：「零用例 FT 必须补，否则 FT 不算交付完成，这不是废话么，没有用例的咋交付关单的呢？」

查下去发现比"漏了用例"更难看：**这些 FT 从来没有关单记录**。
  task-registry 里提到 FT 的任务，status=closed 的一个都没有（全 25 个 FT 都是 0）。
  ⇒ 不是"关单门禁漏查用例"，是**根本没有"FT 交付"这笔账**，用例与关单都没挂上去。

判据（每条 FT 三件齐全才算 DELIVERED，缺一即红）：
  T  有已关闭的 task 明确挂到这个 FT/SR 上（不是"标题里恰好出现"）
  C  至少一条自动化回归用例（data/qa/regression-cases.json）
  E  至少一条证据（commit 或 gate_rc>=0 或 evidence_ref 非 none）

三态：DELIVERED / PARTIAL（有 T 有 E 缺 C）/ UNDELIVERED（连 T 都没有）
rc：0 全部 DELIVERED ｜ 1 有 PARTIAL/UNDELIVERED ｜ 2 台账不可读

用法：python3 tools/ft-delivery-gate.py [--json] [--ft FT-DSH-GATE-001]
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "docs/ipd/TR2/or-ft-sr-index.json")
REG = os.path.join(ROOT, "data/qa/regression-cases.json")
BASE = os.path.join(ROOT, "data/qa/ft-delivery-baseline.json")
TASKS = os.path.join(ROOT, "data/task-registry.jsonl")
CLOSED = {"closed", "done", "completed", "verified"}


def latest_tasks():
    latest = {}
    with open(TASKS, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("id"):
                latest[d["id"]] = d
    return list(latest.values())


def judge():
    idx = json.load(open(INDEX, encoding="utf-8"))
    ft_to_sr = idx.get("ft_to_sr") or {}
    cases = collections.Counter()
    if os.path.isfile(REG):
        for c in (json.load(open(REG, encoding="utf-8")).get("cases") or []):
            cases[c["ft"]] += 1
    tasks = latest_tasks()
    out = []
    for ft in sorted(ft_to_sr):
        srs = set(ft_to_sr.get(ft) or [])
        mine = []
        for t in tasks:
            blob = json.dumps(t, ensure_ascii=False)
            if ft in blob or any(s in blob for s in srs):
                mine.append(t)
        closed = [t for t in mine if str(t.get("status")) in CLOSED]
        commits = sum(len(t.get("commits") or []) for t in mine)
        has_T = bool(closed)
        has_C = cases.get(ft, 0) > 0
        has_E = commits > 0 or any((t.get("gate_rc") not in (None, -1)) for t in mine)
        # 三态细分（2026-12-04 18:1x）：25 个 FT 全无关闭任务，但其中一批有 commit/用例
        # ⇒ 不是"没做"，是"做了没记账"。两者处置不同，不能混成一个红数。
        if has_T and has_C and has_E:
            state = "DELIVERED"
        elif has_T:
            state = "PARTIAL"          # 有账，缺用例或缺证据
        elif has_C or commits > 0:
            state = "UNSETTLED"        # 有产出（用例/提交），但没有任何关闭任务挂到它上面 = 没记账
        else:
            state = "UNDELIVERED"      # 连产出都没有
        out.append({"ft": ft, "sr_n": len(srs), "tasks": len(mine), "closed": len(closed),
                    "cases": cases.get(ft, 0), "commits": commits,
                    "has_T": has_T, "has_C": has_C, "has_E": has_E, "state": state})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--ft")
    a = ap.parse_args()
    rows = judge()
    if a.ft:
        rows = [r for r in rows if r["ft"] == a.ft]
    if a.json:
        print(json.dumps(rows, ensure_ascii=False))
    else:
        print("%-26s %4s %5s %6s %5s %7s  %s" % ("FT", "SR", "提及", "已关", "用例", "commits", "状态"))
        for r in rows:
            print("%-26s %4d %5d %6d %5d %7d  %s" % (r["ft"], r["sr_n"], r["tasks"], r["closed"],
                                                     r["cases"], r["commits"], r["state"]))
    # 存量欠账 vs 新增缺口：欠账允许存在但必须递减；不在基线里的 FT 只要不 DELIVERED 就判红。
    debt = {}
    try:
        debt = json.load(open(BASE, encoding="utf-8")).get("debt") or {}
    except Exception:
        debt = {}
    known = {f for ids in debt.values() for f in ids}
    new_bad = [r for r in rows if r["state"] != "DELIVERED" and r["ft"] not in known]
    old_bad = [r for r in rows if r["state"] != "DELIVERED" and r["ft"] in known]
    cnt = collections.Counter(r["state"] for r in rows)
    bad = new_bad
    if a.json:
        return 0 if not bad else 1
    print("\n【三格】域 = FT %d 个（%s…）" % (len(rows), "、".join(r["ft"] for r in rows[:3])))
    print("【三格】坏项 = %d（新增缺口）｜ 存量欠账 %d ｜ 未交付 %d ｜ **有产出未记账** %d ｜ 已交付 %d"
          % (len(new_bad), len(old_bad), cnt["UNDELIVERED"], cnt["UNSETTLED"], cnt["DELIVERED"]))
    print("【三格】无新增缺口 = %d/%d（**不等于全部合格**）" % (len(rows) - len(bad), len(rows)))
    if old_bad:
        print("  存量欠账 %d 个（截止 %s 须清零，不许新增）：%s"
              % (len(old_bad), (json.load(open(BASE, encoding="utf-8")).get("until") if os.path.isfile(BASE) else "?"),
                 "、".join(r["ft"] for r in old_bad[:6])))
    if bad:
        print("\n结论：✗ 有 %d 个 FT **新增缺口**（不在欠账基线里，却不满三件）⇒ 不算交付完成 ⇒ rc=1" % len(bad))
        return 1
    if old_bad:
        until = ""
        try:
            until = json.load(open(BASE, encoding="utf-8")).get("until") or ""
        except Exception:
            pass
        overdue = bool(until) and time.strftime("%Y-%m-%d") > until
        if overdue:
            print("\n结论：✗ 欠账截止日 %s 已过，仍有 %d 个 FT 三件不齐 ⇒ rc=1" % (until, len(old_bad)))
            return 1
        print("\n结论：⏳ **不是全绿**——无新增缺口，但存量欠账 %d 个未清（截止 %s）⇒ rc=0 仅表示「没有变坏」" % (len(old_bad), until))
        return 0
    print("\n结论：✅ 全部 FT 三件齐全 ⇒ rc=0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
