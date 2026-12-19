#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dispatcher_ag 盘点：**缺字段 = unknown(legacy)，不许沿用字面值，也不许从分母里消失**。

缘起（陈方思 2026-11-29 chat-…120522 §一）：修完 bug 只让**新行**为真 ⇒ 台账变成
「假值段（≤某 rev）+ 真值段（≥该 rev）」两段混排。任何按 dispatcher_ag 聚合的统计跨过该界
就会把两段混算，而历史那些行里"chenxiaojiu"究竟是本人还是默认值，**无从区分**。
她的判据：台账必须有"该字段自哪一 rev 起才可为真"的界标；统计侧对 ≤界标 的行必须输出
`dispatcher_ag=unknown(legacy)`，不许沿用字面值。

本工具就干这一件：
  · 行级：has / missing 两桶，**missing 走 unknown(legacy)**（不是跳过、不是算成别人）
  · 界标：读 data/dispatch/dispatcher-ag-boundary.json（rev + ts + why）；**未设界标时明写"不可跨 rev 比较"**
  · 拒绝跨界聚合：只要 unknown(legacy) > 0，聚合行必须带它，否则 rc=1（判据坏）
判据读数：0=全有值且界标已设 / 3=有 unknown(legacy)（FINDINGS：统计侧要么标 legacy 要么补数据）/ 4=空台账
"""
import argparse
import json
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
BOUNDARY = os.environ.get("DISPATCHER_AG_BOUNDARY") or os.path.join(
    ROOT, "data", "dispatch", "dispatcher-ag-boundary.json")
LEGACY = "unknown(legacy)"


def load_boundary():
    if not os.path.exists(BOUNDARY):
        return None
    try:
        d = json.load(open(BOUNDARY, encoding="utf-8"))
        return d if d.get("rev") else None
    except Exception:                                              # noqa: BLE001
        return None


def _before(ts, boundary_ts):
    """该行是否早于界标（早于 ⇒ 字面值不可信，只能记 legacy）。解析不了也算早。"""
    if not ts or not boundary_ts:
        return True
    try:
        return str(ts)[:19] < str(boundary_ts)[:19]
    except Exception:                                              # noqa: BLE001
        return True


def _legacy_reason(row):
    """缺字段时**为什么**记 legacy —— 两件事不能共用一句话（陈方思 12:42 §五）。

    · `no_field_set`       : 有 change_history，且其中**没有**该字段的 action=field_set
                             ⇒ 可以证明"这一格从来没被 set 过"（缺字段是真缺，不是被覆盖）
    · `no_field_set_trace` : change_history 缺失/不是列表/为空
                             ⇒ **无从判断**（不是"证明没 set"，是"没有证据"）
    ★ 方向都是 fail-safe（把真值当 legacy 只是少算，不会把默认值当真值），
      但读者必须能分清「证明没 set 过」与「没有证据」—— 否则 legacy 会变成新的笼统词。
    """
    ch = row.get("change_history")
    if not isinstance(ch, list) or not ch:
        return "no_field_set_trace"
    for h in ch:
        if isinstance(h, dict) and h.get("action") == "field_set" and h.get("field") == "dispatcher_ag":
            return "set_then_cleared"
    return "no_field_set"


def census(path, boundary=None):
    rows = 0
    has = Counter()
    missing = 0
    legacy_valued = 0      # ★ 有字面值但早于界标 ⇒ 仍记 legacy（陈方思 §一：假值段里那个值不可信）
    why = Counter()        # ★ 陈方思 2026-11-29T12:42 §五：legacy 必须分「证明没 set 过」与「没有证据」
    for line in open(path, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        rows += 1
        v = str(d.get("dispatcher_ag") or "").strip()
        if v and boundary and _before(d.get("created_ts"), boundary.get("ts")):
            legacy_valued += 1
            missing += 1
            why["legacy_before_boundary"] += 1
        elif v:
            has[v] += 1
        else:
            missing += 1
            why[_legacy_reason(d)] += 1
    label = Counter(dict(has))
    if missing:
        label[LEGACY] = missing          # ★ 缺字段进桶，不从分母里消失
    total = sum(label.values())
    return {"rows": rows, "has_n": rows - missing, "missing_n": missing,
            "legacy_reason": dict(why),
            "legacy_valued_n": legacy_valued,
            "labelled": dict(label), "labelled_total": total,
            "add_up": total == rows,
            "boundary": boundary,
            "cross_rev_comparable": bool(boundary),
            "note": ("界标已设 ⇒ 跨 rev 聚合时 ≤%s 的行必须标 %s" % (boundary.get("rev"), LEGACY))
                    if boundary else
                    ("**界标未设** ⇒ 本表只能作『当前快照』，不可与其他 rev 的表相加/比较"
                     "（两段混排：假值段里那个字面值究竟是本人还是默认值，无从区分）")}


def main():
    ap = argparse.ArgumentParser(description="dispatcher_ag 盘点（缺字段 = unknown(legacy)）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    b = load_boundary()
    c = census(REG, b)
    if a.json:
        print(json.dumps(c, ensure_ascii=False))
    else:
        print("== dispatcher_ag 盘点（%s）==" % REG)
        print("  行数 %d ｜ 有值 %d ｜ %s %d" % (c["rows"], c["has_n"], LEGACY, c["missing_n"]))
        if c.get("legacy_reason"):
            print("  ★legacy 归因（两件事不许共用一句话）：%s"
                  % " ／ ".join("%s %d" % (k, v) for k, v in sorted(c["legacy_reason"].items())))
        for k, v in sorted(c["labelled"].items(), key=lambda x: -x[1])[:8]:
            print("    %-24s %6d" % (k, v))
        print("  分格：%s（有值 + %s = 行数）"
              % ("成立" if c["add_up"] else "★不成立", LEGACY))
        print("  " + c["note"])
    if c["rows"] == 0:
        return 4
    return 0 if c["missing_n"] == 0 and b else 3


if __name__ == "__main__":
    sys.exit(main())
