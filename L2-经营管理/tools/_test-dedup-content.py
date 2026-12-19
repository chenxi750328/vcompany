#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：**去重命中必须核一遍正文** —— 同键 ≠ 同一件事（陈方弦 2026-11-29T04:19 之后那一刀）。

现场：`dedup_key(category, doc, target, title)` **不含正文**，于是同一件事的第 N 版与同一件事在去重上同形。
实测：hash 全为 `4e1ee8e22e5b0f61` 的四行，note 长度 825 / 1171 / 1180 / **1580** 字 —— 正文全不同、hash 全相同；
supersede 之后 DUP 指向的是**旧那一条**（前提已被推翻的那版）⇒ 按它去读会读到错的前提。

一阶 同一行正文 ⇒ same=True（幂等成功可以是真话）
一阶 不同正文   ⇒ same=False 且 why 里明说"第 N 版/旧前提"
二阶 键在队列里找不到 ⇒ found=False / same=None（**不可判，不是相同**）
三阶 变异：把正文比较去掉（恒 same=True）⇒ 一阶那条必须变红
"""
import importlib.util as ilu
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGE = os.path.join(ROOT, "tools", "stage-president-item.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def load():
    sp = ilu.spec_from_file_location("stage_mod", STAGE)
    m = ilu.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def main():
    m = load()
    q = os.path.join(ROOT, "reports", "president-pending-queue.jsonl")
    rows = [json.loads(x) for x in open(q, encoding="utf-8") if x.strip()]
    key = "RUL-GATE-SIGNOFF-GAP-20261129-024253"
    cand = [r for r in rows if str(r.get("id")) == key]
    if not cand:
        print("  ⏳ 不可判：队列里没有 %s（判据件不猜数据）" % key)
        print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
        return 0

    print("一阶 同键同文 ⇒ 幂等成功是真话")
    orig = cand[0].get("note") or ""
    d1 = m.dedup_content_diff(key, orig)
    ck("同键 + 正文一致 ⇒ same=True", d1.get("same") is True, d1.get("why"))

    print("\n一阶 空正文 ⇒ 不可判（不是幂等成功，也不是新版）（陈方弦 12:26 §二）")
    d0 = m.dedup_content_diff(key, "")
    ck("本次正文为空 ⇒ same=None（空正文 ≠ 相同正文）", d0.get("same") is None, d0.get("why"))
    ck("不可判的 why 必须写明『不可判』且点出空正文",
       ("不可判" in str(d0.get("why"))) and ("空" in str(d0.get("why"))), d0.get("why"))
    # 两侧都空：既有行是空串、本次也空 —— 旧实现在这里判 same=True（18 行互认幂等的成因）
    _q2 = os.path.join(ROOT, "reports", "president-pending-queue.jsonl")
    _empty = [json.loads(x) for x in open(_q2, encoding="utf-8") if x.strip()]
    _empty = [r for r in _empty if not str(r.get("note") or "").strip()]
    if _empty:
        d0b = m.dedup_content_diff(str(_empty[0].get("id")), "")
        ck("★ 两侧都空 ⇒ same=None（不是 True）—— 这是 18 行互认幂等的成因",
           d0b.get("same") is None, (d0b.get("same"), d0b.get("why")))
    else:
        print("  ⏳ 队列里没有空正文行，本断言跳过（不猜数据）")

    print("\n一阶 同键异文 ⇒ 第 N 版（不是幂等）")
    d2 = m.dedup_content_diff(key, orig + " 追加一句（模拟改版）")
    ck("同键 + 正文不同 ⇒ same=False", d2.get("same") is False, d2.get("why"))
    ck("why 里必须点明「第 N 版 / 旧前提」（否则读者仍当幂等）",
       ("第 N 版" in str(d2.get("why"))) or ("旧前提" in str(d2.get("why"))), d2.get("why"))
    ck("两侧长度都要给（否则无法判断差多少）",
       isinstance(d2.get("incoming_len"), int) and isinstance(d2.get("existing_len"), int)
       and d2["incoming_len"] > d2["existing_len"], (d2.get("incoming_len"), d2.get("existing_len")))

    print("\n二阶 键不在队列 ⇒ 不可判（不是相同）")
    d3 = m.dedup_content_diff("RUL-NOT-EXIST-000000", "任意")
    ck("找不到 ⇒ found=False 且 same=None", d3.get("found") is False and d3.get("same") is None, d3.get("why"))

    print("\n三阶 变异：去掉正文比较（恒 same=True）⇒ 一阶第二条必须变红")
    src = open(STAGE, encoding="utf-8").read()
    mutant = src.replace("    same = [r for r in rows if _norm_ws(r.get(\"note\")) == want]",
                         "    same = list(rows)  # MUTANT：不比较正文")
    ck("变异确实落在被断言的那条路上（替换发生）", mutant != src, "替换未生效 ⇒ 本题无效")
    # 变异体必须落在 tools/ 里（它有同目录兄弟模块 import，放 /tmp 会 FileNotFoundError ⇒ 判据件自己崩，
    # 而"判据件崩了"与"判据件红了"在只看 rc 的报表上同形）。用完立刻删，避免被落盘即提交带走。
    mp = os.path.join(ROOT, "tools", "_mutant-dedup-content-tmp.py")
    try:
        open(mp, "w", encoding="utf-8").write(mutant)
        sp = ilu.spec_from_file_location("stage_mutant", mp)
        mm = ilu.module_from_spec(sp)
        sp.loader.exec_module(mm)
        d4 = mm.dedup_content_diff(key, "完全不同的正文")
        ck("变异体把「同键异文」判成 same=True（证明原件不是恒真）", d4.get("same") is True, d4.get("same"))
    finally:
        if os.path.exists(mp):
            os.unlink(mp)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
