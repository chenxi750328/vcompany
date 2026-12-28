#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""template-source-gate.py —— 真源声明三字段组合门（VP 2026-11-30T13:53 六）

VP 要求：`meta.source`（当前生效）／`approved_source`（批准）／`pending_change`（待裁）
**必须能组合出唯一结论**，三者互相矛盾时 rc=22；并把 8 种组合写死在工具里、自证里各跑一遍。

★ 存在性 ×3（source / approved_source / pending_change）= **8 种组合**，每一种都必须有且只有一个结论。
  下表就是那张表（代码即文档，逐行给出结论与 rc）：

| # | source | approved | pending | 结论 |
|---|--------|----------|---------|------|
| 1 |  有    |   无     |   无    | rc=22 无批准基准 —— 无法判断"当前源是否被批过" |
| 2 |  有    |   无     |   有    | rc=22 有待裁但无基准 —— 连"从哪一版改到哪一版"都拼不出 |
| 3 |  有    |   有     |   无    | source==approved ⇒ OK ACTIVE；不等 ⇒ rc=22 变更未获批准 |
| 4 |  有    |   有     |   有    | source==approved 且 pending.to!=source ⇒ OK ACTIVE_WITH_PENDING
|                              | source==approved 且 pending.to==source  ⇒ OK 但**陈旧 pending**（待裁的就是现行）
|                              | source!=approved                         ⇒ rc=22 矛盾（未批准已生效） |
| 5 |  无    |  任意    |  任意   | rc=22 无当前源 |

★ 为什么"不求快、只求唯一"：三字段各自看起来都正常，**矛盾只出现在组合里**；
  单看任何一个字段的判据都会放过矛盾组合（这与"两处都在防御，其中一处是死的"同族）。
"""
import argparse
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DECL = os.path.join(ROOT, "config/flow/template-source.json")


def verdict(d):
    """输入声明 dict，返回 (rc, code, why, extra)。**纯函数**，8 种组合都走这一处。"""
    s = d.get("source")
    a = d.get("approved_source")
    p = d.get("pending_change")
    pto = (p or {}).get("to") if isinstance(p, dict) else None
    pref = (p or {}).get("ref") if isinstance(p, dict) else None
    if not s:
        return 22, "NO_CURRENT_SOURCE", "source 缺失 ⇒ 没有『现在生效的是哪一代』", {}
    if not a:
        return 22, "NO_APPROVED_BASELINE", (
            "approved_source 缺失（pending %s）⇒ 没有批准基准，无法判断当前源是否被批过"
            % ("存在" if p else "也无")), {"next_action": "fix_declaration"}
    if s != a and not p:
        return 22, "UNAPPROVED_CHANGE", (
            "source=%s ≠ approved_source=%s 且无 pending_change ⇒ 真源变更未获批准" % (s, a)), \
            {"next_action": "approve_or_rollback"}
    if s != a and p:
        return 22, "UNAPPLIED_APPROVAL_CONFLICT", (
            "source=%s ≠ approved=%s 且 pending.to=%s（ref=%s）⇒ 矛盾：未批准的变更已在生效，或有批准未落地"
            % (s, a, pto, pref)), {"next_action": "stage_president_item"}
    # s == a
    if p and pto == s:
        return 0, "STALE_PENDING", (
            "现行 source 与 pending.to 相同（ref=%s）⇒ **待裁的就是现行**，pending 应清理或说明" % pref), \
            {"warn": True}
    if p:
        return 0, "ACTIVE_WITH_PENDING", (
            "现行 source=%s 已批准；pending.to=%s（ref=%s）待裁" % (s, pto, pref)), {}
    return 0, "ACTIVE", "source==approved_source=%s 且无 pending" % s, {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    d = json.load(io.open(DECL, encoding="utf-8"))
    rc, code, why, extra = verdict(d)
    print("域=config/flow/template-source.json｜source=%s｜approved=%s｜pending=%s"
          % (d.get("source"), d.get("approved_source"), (d.get("pending_change") or {}).get("to")))
    print("%s %s｜%s" % ("✗" if rc else "·", code, why))
    print("三格：域=真源声明组合｜坏项=%d｜通过=%s｜rc=%d" % (1 if rc else 0, "NO" if rc else "YES", rc))
    return rc


def selftest():
    """8 种组合各跑一次：每格必须给出**唯一结论**，矛盾格必须 rc≠0。"""
    cases = [
        ("1 有/无/无", {"source": "V4"}, 22, "NO_APPROVED_BASELINE"),
        ("2 有/无/有", {"source": "V4", "pending_change": {"to": "V5", "ref": "X"}}, 22, "NO_APPROVED_BASELINE"),
        ("3a 有/有/无 相等", {"source": "V4", "approved_source": "V4"}, 0, "ACTIVE"),
        ("3b 有/有/无 不等", {"source": "V5", "approved_source": "V4"}, 22, "UNAPPROVED_CHANGE"),
        ("4a 有/有/有 pending≠现行", {"source": "V4", "approved_source": "V4",
                                     "pending_change": {"to": "V5", "ref": "X"}}, 0, "ACTIVE_WITH_PENDING"),
        ("4b 有/有/有 pending==现行", {"source": "V4", "approved_source": "V4",
                                      "pending_change": {"to": "V4", "ref": "X"}}, 0, "STALE_PENDING"),
        ("4c 有/有/有 且 source≠approved", {"source": "V5", "approved_source": "V4",
                                            "pending_change": {"to": "V5", "ref": "X"}}, 22,
         "UNAPPLIED_APPROVAL_CONFLICT"),
        ("5 无/—/—", {}, 22, "NO_CURRENT_SOURCE"),
    ]
    bad = 0
    conv = {}
    for name, d, want_rc, want_code in cases:
        rc, code, why, _x = verdict(d)
        ok = (rc == want_rc and code == want_code)
        conv.setdefault(code, 0)
        conv[code] += 1
        print("[%s] %-24s ⇒ rc=%d %-28s %s" % ("PASS" if ok else "FAIL", name, rc, code, why[:46]))
        if not ok:
            bad += 1
    print("组合覆盖：%d/8 种（结论码：%s）" % (len(cases), conv))
    print("三格：域=组合门自证｜坏项=%d｜通过=%s" % (bad, "YES" if bad == 0 else "NO"))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
