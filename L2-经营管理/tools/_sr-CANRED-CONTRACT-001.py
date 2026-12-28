#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-CANRED-CONTRACT-001：can_red_proof 必须是**三种取值之一**，散文不算。

来历（CTO chat-20261204-193545-2d7da0 §四，采纳我的「反例成本三档」并把第三档写死）：
```
秒级 / 分钟级 ⇒ 必须写（真跑过，附命令）
小时级（要起服务）⇒ **必须写「我没验」+ 为什么**，不许写"应当能红"
can_red_proof 只有三种取值：
  tested              我真跑过，附命令
  not_tested_hours    小时级，未验，附原因
  缺字段               ⇒ 视为未写（红）
```
★ 为什么散文必须算红（不是"格式洁癖"）：
```
「--selftest 阶2/阶4：造一张不带前缀的新卡 ⇒ 红」看起来很像证据，但它**不可机判**：
  机检无法从这句话里取出"跑了哪条命令"，也就无法在下一轮重跑它。
⇒ 散文版 can_red_proof 的寿命 = 写它的那一刻；结构化版才是可复算的。
★ 这与「扫散文做元判据命中率 0%」同族，但方向相反：
  那次是**判据去读散文**（读不懂 ⇒ 噪音）；这次是**要求作者写结构**（写不出 ⇒ 红）。
  结论一样：**要么结构化，要么不可判。**
```

用法：
  python3 tools/_sr-CANRED-CONTRACT-001.py [--file <json> ...]
  python3 tools/_sr-CANRED-CONTRACT-001.py --selftest
rc：0 全部合规 ｜1 有不合规 ｜2 不可判（文件不存在/为空/无 cases）
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from judge_stamp import stamp_many

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_FILES = ["data/qa/regression-cases-extra.json", "data/qa/regression-cases.json"]

KINDS = ("tested", "not_tested_hours")


def check_one(case):
    """返回 (ok, reason)。ok=False 时 reason 说明缺什么。"""
    cid = case.get("case_id") or "?"
    # ★★★ CTO chat-20261204-223401-ddfde3 §一 升格的口径：**「缺席」必须二次拆分**——
    #   ① 字段不存在（历史格式旧 ⇒ 可宽限）② 字段存在但空（明确没填 ⇒ 红）③ 有值 ④ 解码失败（rc=2）。
    #   三者在判据里的处置完全不同，混成一格就等于把「不存在」写成「没填」。
    #   我原写法 `v is None or not v.strip()` 正是那个混格：None 既可能是"没这个键"也可能是"键在值为 null"。
    if "can_red_proof" not in case:
        return False, ("%s：**字段不存在**（不是「没填」——这条区分决定处置：历史格式旧可宽限，"
                       "新件缺字段必须红）" % cid)
    v = case.get("can_red_proof")
    if v is None or (isinstance(v, str) and not v.strip()):
        return False, "%s：**字段存在但为空**（key 在、值是 null/空串 ⇒ 明确没填 ⇒ 红）" % cid
    if isinstance(v, str):
        # 散文 ⇒ 不可机判 ⇒ 红（除非它恰好以 kind 开头，仍要求结构）
        head = v.strip().split(":", 1)[0].strip()
        if head in KINDS:
            return False, ("%s：can_red_proof 是**字符串**（kind=%r）⇒ 结构不对，"
                           "必须是对象 {\"kind\":…, 附带证据字段}" % (cid, head))
        return False, ("%s：can_red_proof 是**散文** ⇒ 不可机判（取不出要重跑的命令）"
                       % cid)
    if not isinstance(v, dict):
        return False, "%s：can_red_proof 类型 %s 不认识" % (cid, type(v).__name__)
    kind = v.get("kind")
    if kind not in KINDS:
        return False, "%s：kind=%r 不在 %s 之内" % (cid, kind, list(KINDS))
    if kind == "tested":
        cmd = (v.get("cmd") or "").strip()
        if not cmd:
            return False, "%s：kind=tested 但**没给 cmd** ⇒ 下一轮无法重跑" % cid
        return True, ""
    # not_tested_hours
    why = (v.get("why") or "").strip()
    if not why:
        return False, ("%s：kind=not_tested_hours 但**没给 why** ⇒ "
                       "「我没验」必须说明为什么" % cid)
    return True, ""


def report(files):
    _cells = {"不存在": 0, "存在但为空": 0, "有值": 0, "解码失败": 0}
    total = ok_n = 0
    bad = []
    domain_files = 0
    for rel in files:
        p = rel if os.path.isabs(rel) else os.path.join(ROOT, rel)
        if not os.path.exists(p):
            print("  ⏸️ %-38s 不存在（跳过，但计入不可判）" % rel)
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception as e:
            print("  ⏸️ %-38s 读不了：%s" % (rel, e))
            continue
        cs = d.get("cases") if isinstance(d, dict) else d
        if not isinstance(cs, list) or not cs:
            print("  ⏸️ %-38s 无 cases ⇒ 空集不许绿" % rel)
            continue
        domain_files += 1
        for c in cs:
            if not isinstance(c, dict):
                continue
            total += 1
            ok, why = check_one(c)
            if "字段不存在" in (why or ""):
                _cells["不存在"] += 1
            elif "存在但为空" in (why or ""):
                _cells["存在但为空"] += 1
            elif ("不认识" in (why or "")) or ("类型" in (why or "")):
                _cells["解码失败"] += 1
            else:
                _cells["有值"] += 1
            if ok:
                ok_n += 1
            else:
                bad.append(why)
    print()
    print("  域：%d 个文件 ｜用例 **%d 条** ｜合规 %d ｜不合规 %d"
          % (domain_files, total, ok_n, len(bad)))
    if not total:
        print("  ⏸️ 不可判：一条用例都没读到 ⇒ 空集不许绿")
        return 2
    for w in bad[:12]:
        print("    ❌ " + w)
    if len(bad) > 12:
        print("    … 另有 %d 条" % (len(bad) - 12))
    print()
    print("  四格：**字段不存在 %d**｜**存在但为空 %d**｜有值 %d｜解码失败 %d"
          "（★ 不存在≠没填：前者可宽限，后者必须红；混成一格等于把「没有」写成「没写」）"
          % (_cells["不存在"], _cells["存在但为空"], _cells["有值"], _cells["解码失败"]))
    print("  结论：合规 %d/%d ⇒ rc=%d" % (ok_n, total, 0 if not bad else 1))
    return 0 if not bad else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    T = {"kind": "tested", "cmd": "python3 tools/x.py --selftest"}
    H = {"kind": "not_tested_hours", "why": "要起 8300 服务，本轮没起"}
    rep("阶1 tested + cmd ⇒ 合规", check_one({"case_id": "a", "can_red_proof": T})[0], "ok")
    rep("阶2 ★tested 但无 cmd ⇒ 红（下一轮无法重跑）",
        not check_one({"case_id": "a", "can_red_proof": {"kind": "tested"}})[0], "red")
    rep("阶3 ★not_tested_hours + why ⇒ 合规（明说没验也是合规）",
        check_one({"case_id": "a", "can_red_proof": H})[0], "ok")
    rep("阶4 ★not_tested_hours 但无 why ⇒ 红（「我没验」必须说为什么）",
        not check_one({"case_id": "a", "can_red_proof": {"kind": "not_tested_hours"}})[0], "red")
    rep("阶5 ★★散文 ⇒ 红（不可机判，取不出要重跑的命令）",
        not check_one({"case_id": "a", "can_red_proof": "阶2/阶4：造一张不带前缀的新卡 ⇒ 红"})[0], "red")
    rep("阶6a ★字段**不存在** ⇒ 红（且理由必须写「不存在」不是「没填」）",
        not check_one({"case_id": "a"})[0] and "字段不存在" in check_one({"case_id": "a"})[1],
        check_one({"case_id": "a"})[1][:44])
    rep("阶6b ★字段**存在但为空** ⇒ 红（理由必须与「不存在」区分开）",
        not check_one({"case_id": "a", "can_red_proof": None})[0]
        and "存在但为空" in check_one({"case_id": "a", "can_red_proof": None})[1],
        check_one({"case_id": "a", "can_red_proof": None})[1][:44])
    rep("阶6 ★缺字段 ⇒ 红（视为未写）",
        not check_one({"case_id": "a"})[0], "red")
    rep("阶7 kind 取值以外（如 'maybe'）⇒ 红",
        not check_one({"case_id": "a", "can_red_proof": {"kind": "maybe"}})[0], "red")
    rep("阶8 空字符串 ⇒ 红（不是「写了个空」就算写了）",
        not check_one({"case_id": "a", "can_red_proof": "   "})[0], "red")
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--file", action="append")
    a = ap.parse_args()
    if a.selftest:
        return _st()
    fs = a.file or DEFAULT_FILES
    # ★ 读数必须带执行时刻与输入 sha（CTO chat-20261204-204953 第二点：
    #   "判据读数必须带执行时刻，否则又变成两人两数"）
    stamp_many(fs)
    return report(fs)


if __name__ == "__main__":
    sys.exit(main())
