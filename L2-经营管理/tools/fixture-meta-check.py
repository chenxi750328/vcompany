#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""夹具元核对：在拿一对 before/after 去判之前，先把**它自己的形状**打印出来。

为什么：今天三次栽在同一族——「我描述的形状」与「夹具实际的形状」不符：
  ① 字段名错（拿不存在的 fingerprint 分组 ⇒ 788 行全归一个 key）
  ② 域取末行（按行数报 259 项，按 id 去重后实际 3 张）
  ③ 把「1→2 且新增项与已有项逐字段相同（=重复追加）」描述成「0→1 全新回填」
⇒ 三次都产出了看起来有理、但结论无效的判决。
  形状没打印出来的夹具，结论不可引用。

本工具对一对 pending-rulings 形状的 JSON 回答五个问题（全部是客观事实，没有判断）：
  Q1 各数组条数 before→after
  Q2 同 id 出现在多个桶吗（有 ⇒ 后续判据可能被与本次语义无关的属性触发）
  Q3 哪些卡发生了「列表增长」，增长项是**全新**还是**与已有项逐字段相同**（=重复）
  Q4 哪些卡发生了标量字段值变化
  Q5 判定：这次变更的形状是「只追加」/「重复追加」/「改写」/「跨桶搬移」/「无变化」

用法：
  python3 tools/fixture-meta-check.py before.json after.json
rc：0 打印成功 ｜ 2 输入不可读
"""
from __future__ import annotations

import json
import sys

ARRAYS = ("president_items", "archived_items", "incomplete_items", "malformed_items")
LIST_FIELDS_HINT = ("withdraw_history", "superseded_chain")


def load(p):
    return json.load(open(p, encoding="utf-8"))


def index(d):
    """id → (桶, 卡)；同 id 多桶时收集全部"""
    idx = {}
    for k in ARRAYS:
        for c in (d.get(k) or []):
            if isinstance(c, dict) and c.get("id"):
                idx.setdefault(c["id"], []).append((k, c))
    return idx


def cards_of(d, cid):
    out = {}
    for k in ARRAYS:
        for c in (d.get(k) or []):
            if isinstance(c, dict) and c.get("id") == cid:
                out[k] = c
    return out


def main(argv):
    if len(argv) != 3:
        print("用法：python3 tools/fixture-meta-check.py BEFORE.json AFTER.json")
        return 2
    try:
        b, a = load(argv[1]), load(argv[2])
    except Exception as e:
        print("⏭️ 不可判：输入读不了（%s）" % e)
        return 2

    print("=== 夹具元核对（先打印形状，再拿去判）===")
    print("\nQ1 各数组条数：")
    for k in ARRAYS:
        nb, na = len(b.get(k) or []), len(a.get(k) or [])
        flag = "" if nb == na else ("  ← +%d" % (na - nb) if na > nb else "  ← %d" % (na - nb))
        print("   %-18s %3d → %3d%s" % (k, nb, na, flag))

    ib, ia = index(b), index(a)
    print("\nQ2 同 id 出现在多个桶（会触发与『能不能追加』无关的判据）：")
    dup = {cid: [k for k, _ in v] for cid, v in ia.items() if len(v) > 1}
    if dup:
        for cid, ks in list(dup.items())[:8]:
            print("   ⚠️ %s 同时在 %s" % (cid, ks))
        print("   ⇒ 拿这对夹具判『追加语义』时，跨桶属性会一起被触发，结论可能被带偏")
    else:
        print("   ✅ 无跨桶重复")

    print("\nQ3 列表字段变化（增长项是全新还是重复）：")
    any_list = False
    for cid in sorted(set(ib) | set(ia)):
        cb, ca = cards_of(b, cid), cards_of(a, cid)
        for k in ARRAYS:
            if k not in ca:
                continue
            old, new = cb.get(k) or {}, ca.get(k) or {}
            for f in LIST_FIELDS_HINT:
                if f not in new:
                    continue
                ob, nw = old.get(f) or [], new.get(f) or []
                if not isinstance(ob, list) or not isinstance(nw, list) or ob == nw:
                    continue
                any_list = True
                added = nw[len(ob):] if nw[:len(ob)] == ob else None
                if added is None:
                    print("   %s.%s 形状=%s → %s **非前缀变化（=改写/删项）**" % (cid, f, len(ob), len(nw)))
                elif not added:
                    print("   %s.%s %d → %d **变短或等长（裁掉）**" % (cid, f, len(ob), len(nw)))
                else:
                    for e in added:
                        s = "    %s.%s +1 项：%s" % (cid, f, json.dumps(e, ensure_ascii=False, sort_keys=True)[:90])
                        if e in ob:
                            print(s + "   ⇒ **与已有项逐字段相同 = 重复追加**")
                        else:
                            print(s + "   ⇒ 全新项（合法回填形状）")
    if not any_list:
        print("   （无列表字段变化）")

    print("\nQ4 标量字段值变化：")
    any_sc = False
    for cid in sorted(set(ib) & set(ia)):
        cb, ca = cards_of(b, cid), cards_of(a, cid)
        for k in ARRAYS:
            if k not in ca or k not in cb:
                continue
            old, new = cb[k], ca[k]
            for f in sorted(set(old) | set(new)):
                if f in LIST_FIELDS_HINT:
                    continue
                if old.get(f) != new.get(f):
                    any_sc = True
                    print("   %s  %s: %r → %r" % (cid, f, old.get(f), new.get(f)))
    if not any_sc:
        print("   （无标量变化）")

    print("\nQ5 形状判定（客观汇总，不做合规判断）：")
    print("   ★ 拿这对夹具之前，请先核对你描述的形状与上面一致；不一致 ⇒ 结论无效。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
