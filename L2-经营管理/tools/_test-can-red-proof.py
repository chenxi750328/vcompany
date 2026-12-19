#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每条回归用例必须写清「它怎么被证伪」，并按反例成本分档（CTO 2026-12-04 19:4x，采纳测试席 §五）。

口径：`can_red_proof` 只许三种状态
  · tested            —— 我真跑过：字段里必须出现 `selftest` 或 `阶`，或 `没验` 之外的具体命令描述
  · not_tested_hours  —— 小时级（要起服务）没验：**必须写 why**，不许写"应当能红"
  · 缺字段/空串        —— 红（等于没写）

为什么分档：秒级/分钟级成本的证伪**必须做**；小时级的**必须说没做**。
两者的区别不是勤快，而是**读者能不能知道这条绿是不是验过的**。

用法：python3 tools/_test-can-red-proof.py [--json]
rc：0 全部写明 ｜ 1 有缺/空/空口"应当" ｜ 2 不可判（无用例）
"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ["data/qa/regression-cases.json", "data/qa/regression-cases-extra.json"]
VAGUE = ("应当能红", "应该能红", "理论上会红", "估计能红")


def cases_of(p):
    if not os.path.isfile(os.path.join(ROOT, p)):
        return []
    d = json.load(open(os.path.join(ROOT, p), encoding="utf-8"))
    return d.get("cases") or (d if isinstance(d, list) else [])


def main():
    tested = declared = missing = vague = 0
    bad = []
    total = 0
    for f in FILES:
        for c in cases_of(f):
            total += 1
            cid = c.get("case_id") or c.get("sr") or "?"
            v = c.get("can_red_proof")
            if not v or not str(v).strip():
                missing += 1
                bad.append((cid, "缺 can_red_proof（等于没写它怎么被证伪）"))
                continue
            s = str(v)
            if any(x in s for x in VAGUE):
                vague += 1
                bad.append((cid, "空口证伪：%r ⇒ 要么跑一次写 tested，要么写 not_tested_hours + 原因" % s[:40]))
            elif s.strip() == "not_tested_hours":
                if not (c.get("can_red_proof_why") or "").strip():
                    missing += 1
                    bad.append((cid, "声明未验但没写原因"))
                else:
                    declared += 1
            elif "selftest" in s or "阶" in s:
                tested += 1
            else:
                declared += 1
    if total == 0:
        print("⏭️ 不可判：0 条用例 ⇒ 空集不记通过")
        return 2
    print("【三格】域 = %d 条 ｜ 未写明 = %d ｜ 已写明 = %d" % (total, missing + vague, tested + declared))
    print("  实测过 tested=%d ｜ 声明未验 not_tested_hours=%d ｜ 缺=%d ｜ 空口=%d"
          % (tested, declared, missing, vague))
    for cid, why in bad[:8]:
        print("  ❌ %s ｜ %s" % (cid, why))
    rc = 1 if (missing or vague) else 0
    print("结论：未写明 %d 条 ⇒ rc=%d" % (missing + vague, rc))
    return rc


if __name__ == "__main__":
    sys.exit(main())
