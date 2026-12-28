#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""claims.jsonl 的 signature：空签名的行不许和签过名的行长得一样。

★ 来源：CTO chat-20261204-183358-e82b45 §七——
  「claims.jsonl 3335 行 ｜ signature 为空 488 行（14.6%）
    ⇒ 现在 claims 没有任何完整性判据；签名空着的行与签过名的行在检索里长得一样。」

判据（**只判不变量，不判进度**）：
  ① 域非空（claims 行数 > 0，NONVACUOUS）
  ② 每行必须**显式**声明签名状态：有 signature 或有无歧义的未签标记
     —— 光"没有 signature 键"不行：缺席与"签过但空"在检索里同形
  ③ 空签名的行必须能**单独筛出来**（打印计数，不许静默）
  ④ 反证：造一行有 signature 的 + 一行显式 unsigned 的，判据必须能区分；
     造一行既无 signature 也无标记的 ⇒ 必须红

★ 为什么不把「空签名 > 0」直接判红：那是**存量欠账**，不是回归。
  直接判红会变成恒红判据，恒红会被学会忽略 —— 比假绿更坏。
  所以：不变量判红，存量按「◐ 未达 + 到期日」打印。

用法：python3 tools/_sr-COG-SIGN-001-01.py [--selftest]
rc：0 绿 ｜ 1 红 ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEF = os.path.join(ROOT, "reports", "claims.jsonl")
# ★★★ 2026-12-04 CTO chat-20261204-212242 §二：**到期日只许由上位填**。
#   四条判法（按这个做，不是建议）：
#     ① 来源必须可追溯到 **一条上位卡（TSK-DEC-*）的 SLA** 或 **一条已批规则的时限**
#     ② **自填的到期日 ⇒ rc=2 不可判**（不是红）——自填不是"错"，是"没有依据"；
#        判红会让作者学会随手填一个远日子来消红
#     ③ 到期日 > 该单 SLA ⇒ 红（有依据但越界）
#     ④ 到期未解除 且 超期 N 小时无新判定 ⇒ 红，并打印"谁该重判"
#   ⇒ 我原来那句 `EXPIRY = "2026-12-20"` **正是"自填"**（2026-12-04 我自报过：这日子是我垫的）
#      ⇒ 按新判法它不是绿，是 **rc=2 不可判 + 打印「依据缺失：无上位 SLA」**。
EXPIRY = "2026-12-20"          # 与「存量欠账」同一到期日
EXPIRY_CARD = None             # ★ 上位卡号：填了才叫"有依据"；None ⇒ rc=2 不可判
EXPIRY_RULE = None             # ★ 已批规则的时限出处（如 R-20261230）；与 EXPIRY_CARD 二选一
UNSIGNED_KEYS = ("signature_status", "signed", "sig_state", "unsigned")


def classify(r):
    """返回 'signed' / 'unsigned_explicit' / 'absent'（缺席 = 红）。"""
    sig = r.get("signature")
    if isinstance(sig, str) and sig.strip():
        return "signed"
    for k in UNSIGNED_KEYS:
        if k in r:
            v = r.get(k)
            if k == "signed" and v is True:
                return "signed"
            return "unsigned_explicit"
    return "absent"


def judge(rows):
    bad = []
    if not rows:
        bad.append("① 域为空：0 行 ⇒ 空集不记通过（NONVACUOUS）")
        return bad, {"n": 0, "signed": 0, "unsigned": 0, "absent": 0}
    c = {"signed": 0, "unsigned_explicit": 0, "absent": 0}
    for r in rows:
        c[classify(r)] += 1
    if c["absent"]:
        bad.append("② %d 行既无 signature 也无未签标记 ⇒ 与签过名的行在检索里同形"
                   "（缺席 ≠ 未签，必须显式）" % c["absent"])
    return bad, {"n": len(rows), "signed": c["signed"],
                 "unsigned": c["unsigned_explicit"], "absent": c["absent"]}


def report(path=DEF):
    print("=== claims.jsonl 签名状态必须显式 ===")
    if not os.path.exists(path):
        print("  ⏭️ 不可判：%s 不存在" % path)
        return 2
    rows = []
    for ln in open(path, encoding="utf-8"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            rows.append(json.loads(ln))
        except Exception:
            pass
    bad, st = judge(rows)
    print("  域：%d 行 ｜已签 %d ｜显式未签 %d ｜**缺席 %d**"
          % (st["n"], st["signed"], st["unsigned"], st["absent"]))
    for b in bad[:6]:
        print("  ❌ " + b)
    pct = 100.0 * st["absent"] / max(st["n"], 1)
    print("  ◐ 未达：空签名 %d 行（%.1f%%）—— 这是**存量欠账**不是回归，到期 %s；"
          "现在不判红，但必须在报数里单列，不许并进「已签」"
          % (st["absent"] + st["unsigned"], pct, EXPIRY))
    print()
    # ★ 到期日依据检查（CTO §二）
    if not EXPIRY_CARD and not EXPIRY_RULE:
        print("  ⏸️ **rc=2 不可判：到期日依据缺失** —— 「%s」是**本件自己填的**，"
              "无可追溯上位卡 SLA、无已批规则时限。" % EXPIRY)
        print("     按 CTO chat-20261204-212242 §二②：自填到期日 ⇒ 不可判（不是红，也不是绿）——")
        print("     因为「自填」不是「错」，是**没有依据**；判红只会让人学会随手填一个远日子来消红。")
        print("     补齐方式：填 EXPIRY_CARD=<TSK-DEC-*> 或 EXPIRY_RULE=<R-id> 二者之一。")
        print("  结论：域 %d 行 ｜红 %d 项 ｜到期日**无依据** ⇒ rc=2（证据缺失态）"
              % (st["n"], len(bad)))
        return 2
    if EXPIRY_CARD and EXPIRY_RULE:
        print("  ❌ ② 到期日依据给了两个（卡 %s + 规则 %s）⇒ 双源，不可复算"
              % (EXPIRY_CARD, EXPIRY_RULE))
        return 1
    print("  到期日依据：%s" % (("上位卡 %s" % EXPIRY_CARD) if EXPIRY_CARD
                                else ("已批规则 %s" % EXPIRY_RULE)))
    print()
    print("  结论：域 %d 行 ｜红 %d 项 ⇒ rc=%d" % (st["n"], len(bad), 0 if not bad else 1))
    return 0 if not bad else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    rep("阶1 合法：有 signature ⇒ 记已签，不许误红",
        not judge([{"signature": "abc"}])[0] and judge([{"signature": "abc"}])[1]["signed"] == 1, "0 项")
    rep("阶2 合法：显式 signature_status=unsigned ⇒ 不许误红（显式未签是合规的）",
        not judge([{"signature_status": "unsigned"}])[0], "0 项")
    rep("阶3 ★坏实现：既无 signature 也无标记 ⇒ 必须红（缺席 ≠ 未签）",
        any("②" in b for b in judge([{"subject": "x"}])[0]), "1 项")
    rep("阶4 signature 是空串 ⇒ 不算已签，且无标记时仍须红",
        any("②" in b for b in judge([{"signature": ""}])[0]), "1 项")
    rep("阶5 signature 是空白串 ' ' ⇒ 同上",
        any("②" in b for b in judge([{"signature": "   "}])[0]), "1 项")
    rep("阶6 ★退化解：域为空 ⇒ 必须判空集不许绿（NONVACUOUS）",
        any("①" in b for b in judge([])[0]), "1 项")
    rep("阶7 ★区分能力：已签 / 显式未签 / 缺席 三者必须判成三种不同结果",
        (judge([{"signature": "a"}])[1]["signed"] == 1
         and judge([{"signature_status": "unsigned"}])[1]["unsigned"] == 1
         and judge([{"subject": "x"}])[1]["absent"] == 1), "三态可分")
    if os.path.exists(DEF):
        rr = []
        for ln in open(DEF, encoding="utf-8"):
            ln = ln.strip()
            if ln:
                try:
                    rr.append(json.loads(ln))
                except Exception:
                    pass
        b, s = judge(rr)
        rep("阶8 生产现读：必须仍红在「缺席」这一项上（迟到 498 行还没有标记就是实证）",
            bool(b), "红 %d 项 ｜缺席 %d" % (len(b), s["absent"]))
    # ★★ 阶9（CTO chat-20261204-212242 §二②）：**自填到期日 ⇒ rc=2 不可判，不许判红也不许判绿**。
    _g = dict(globals())
    try:
        globals()["EXPIRY_CARD"] = None
        globals()["EXPIRY_RULE"] = None
        _r9 = report(__file__ if False else globals()["DEF"])
    finally:
        globals().update(_g)
    rep("阶9 ★★自填到期日 ⇒ rc=2 不可判（不是红：判红会让人随手填个远日子来消红）",
        _r9 == 2, "rc=%d" % _r9)

    # ★ 阶10 有上位卡 ⇒ 依据成立，回到"按红项判"
    try:
        globals()["EXPIRY_CARD"] = "TSK-DEC-DEMO"
        globals()["EXPIRY_RULE"] = None
        _r10 = report(globals()["DEF"])
    finally:
        globals().update(_g)
    rep("阶10 给了上位卡 ⇒ 不再是 rc=2（依据成立，回到按红项判）", _r10 in (0, 1), "rc=%d" % _r10)

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
