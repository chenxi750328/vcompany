#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""缺陷发现的互查/自查归因（让「互查收益随『查你的人不写这个件』上升」变成可算）。

为什么有这个件（CTO chat-20261204-231804-06a639 §二）
  「两席互查比自查准」这句话**没有字段承接就无法复算**：缺陷清单原来只有
  id/pattern/desc/… 而没有 authored_by / discovered_by / independent。
  ⇒ 结论有了、消费者没有 = 又一次「声明不执行」。

判什么
  按席分组算三个数：**独立发现（互查）/ 自查发现 / 未填归因**
  ★ 未填（null）**单列一格**，绝不并进"自查"——那会把"我不知道"写成"他自己抓的"。

rc
  0 = 归因覆盖完整（每条都有三个字段，且 independent 与 authored/discovered 自洽）
  1 = 有归因缺失/自相矛盾（**不是缺陷本身的问题，是记录不能复算**）
  2 = 文件不存在/读不出

★ 只加不判、不回溯：老条目留 null 就报 null。**不许事后按记忆补一个好看的。**
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FP = os.path.join(ROOT, "data", "qa", "defect-patterns.json")


def judge(d):
    bad, rows = [], []
    for x in d.get("patterns") or []:
        i = x.get("id")
        a, b, ind = x.get("authored_by"), x.get("discovered_by"), x.get("independent")
        if not a or not b:
            rows.append((i, a, b, ind, "missing"))
            continue
        # 自洽：independent 必须等于 (b != a)
        want = "yes" if b != a else "no"
        if ind != want:
            bad.append("%s：independent=%r 与 authored_by/discovered_by 不符（按数据应为 %r）"
                       % (i, ind, want))
        rows.append((i, a, b, ind, "ok" if ind == want else "conflict"))
    return bad, rows


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not os.path.isfile(FP):
        print("  ⏸️ rc=2 不可判：%s 不存在（**不知道归因，不许当没有缺陷**）" % FP)
        return 2
    d = json.load(open(FP, encoding="utf-8"))
    bad, rows = judge(d)
    total = len(rows)
    ok = [r for r in rows if r[4] == "ok"]
    miss = [r for r in rows if r[4] == "missing"]
    ind_yes = [r for r in ok if r[3] == "yes"]
    ind_no = [r for r in ok if r[3] == "no"]
    print("=== 缺陷发现归因（互查 / 自查 / 未填）===")
    print("  对象键 = 一类缺陷形态（一条 pattern=一行）｜总数 %d" % total)
    print("  已填且自洽 **%d** ｜**互查（发现者≠作者）%d** ｜自查 %d ｜**未填 %d**"
          % (len(ok), len(ind_yes), len(ind_no), len(miss)))
    print("  ★ 未填**单列**，不并进自查：并进去等于把「我不知道」写成「他自己抓的」")
    if ok:
        per = {}
        for r in ok:
            per.setdefault(r[2], [0, 0])
            per[r[2]][0 if r[3] == "yes" else 1] += 1
        for k, (y, n) in sorted(per.items(), key=lambda t: -(t[1][0])):
            print("      · 发现者 %-12s 互查 %d ｜自查 %d" % (k, y, n))
    for b in bad:
        print("  ❌ " + b)
    if miss:
        print("  ⚠️ 未填归因的 %d 条（**只加不判、不回溯**；新条目必填）：%s"
              % (len(miss), ", ".join(r[0] for r in miss[:12])))
    print("  结论：归因冲突 %d 条 ｜未填 %d/%d ⇒ rc=%d"
          % (len(bad), len(miss), total, 1 if (bad or miss) else 0))
    print("  TODO(域)=只统计**有归因的**条目；老 28 条未回溯 ⇒ 「互查收益」的样本量很小，别把 %d/%d 当结论"
          % (len(ind_yes), total))
    return 1 if (bad or miss) else 0


def selftest():
    ok, bad = [], []

    def rep(n, c, d=""):
        (ok if c else bad).append(n)

    # 阶1 ★正控：互查一条 + 自查一条，且自洽 ⇒ 不红
    d1 = {"patterns": [
        {"id": "X1", "authored_by": "甲", "discovered_by": "乙", "independent": "yes"},
        {"id": "X2", "authored_by": "甲", "discovered_by": "甲", "independent": "no"}]}
    b1, r1 = judge(d1)
    rep("阶1 ★正控：互查1+自查1 且自洽 ⇒ **不红**", not b1, "红 %d" % len(b1))

    # 阶2 ★负控：independent 标错（把自查标成互查）⇒ 必红
    d2 = {"patterns": [
        {"id": "X3", "authored_by": "甲", "discovered_by": "甲", "independent": "yes"}]}
    b2, _ = judge(d2)
    rep("阶2 ★负控：自查却标成 independent=yes ⇒ **必红**（自洽性必须机检，不能靠良心）",
        len(b2) == 1 and "不符" in b2[0], b2[0][:36] if b2 else "")

    # 阶3 ★负控：缺 discovered_by ⇒ missing（**不许并进自查**）
    d3 = {"patterns": [{"id": "X4", "authored_by": "甲", "independent": "no"}]}
    b3, r3 = judge(d3)
    rep("阶3 ★负控：缺 discovered_by ⇒ 记 missing（**不许当成自查**）",
        not b3 and r3[0][4] == "missing", r3[0][4])

    # 阶4 ★负控：缺 authored_by ⇒ missing
    d4 = {"patterns": [{"id": "X5", "discovered_by": "乙", "independent": "yes"}]}
    _b4, r4 = judge(d4)
    rep("阶4 ★负控：缺 authored_by ⇒ missing", r4[0][4] == "missing", r4[0][4])

    # 阶5 ★自指：真清单读得出且有 %d 条
    d5 = json.load(open(FP, encoding="utf-8"))
    _b5, r5 = judge(d5)
    rep("阶5 ★真清单可读（%d 条）" % len(r5), len(r5) > 0, "%d" % len(r5))

    print("\n自证：%d/%d 通过" % (len(ok), len(ok) + len(bad)))
    if bad:
        print("❌ 失败：%s" % ", ".join(bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
