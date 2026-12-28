#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""「字段存在、结构合法、大面积为空 ⇒ 看起来有，实际答不出话」——覆盖普查（读侧）。

来由（陈正齐 2026-11-29T13:05 §三）：
  doc 字段 62.7% 为空 ⇒ 「片段必须行锚」这条校验最多只对 37.3% 的卡有意义，真正含片段的只有 2.4%；
  ⇒ **一条只在 2.4% 数据上可能触发的校验，讨论它严不严没有意义 —— 先问它管得着多少数据。**
  他把这条与另外两个洞归成一族：
    intent_hash 顶层全空     ⇒ 答不出「核的是哪一版」
    ac-baseline 全 null      ⇒ 答不出「对应哪一版 AC」
  ⇒ 本件给这一族一张**同口径**的表：域（多少张卡）／非空／覆盖%／能不能用来回答它该回答的问题。

口径（三档，不许合并）：
  filled        有值且非空
  present_empty 键在、值为空串/空列表/None（"填了但等于没填"）
  absent_key    键根本不存在（**从来没有写入路径写过它** —— 处置方向与上一条相反：先建键，不是查"为什么写空"）

用法：python3 tools/field-coverage-census.py [--json] [--min-coverage 0.95]
退出码：0 全部字段覆盖达标 ｜3 有字段低于阈值（findings）｜4 域为空不可判
"""
import argparse
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY", os.path.join(ROOT, "data", "task-registry.jsonl"))


def cards(path=REG):
    """末行口径：同一 id 多行时最后一行是真值（append-only 台账）。"""
    last = {}
    for ln in open(path, encoding="utf-8", errors="ignore"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            d = json.loads(ln)
        except Exception:                                          # noqa: BLE001
            continue
        if d.get("id"):
            last[d["id"]] = d
    return last


def _state(row, key, path=None):
    """三档判值。path 支持 `a.b` 形式的嵌套（如 entry.by_session）。"""
    node = row
    parts = key.split(".") if path is None else path.split(".")
    for i, p in enumerate(parts):
        if not isinstance(node, dict) or p not in node:
            return "absent_key"
        node = node[p]
    if node is None or (isinstance(node, (str, list, dict, tuple)) and len(node) == 0):
        return "present_empty"
    if isinstance(node, str) and not node.strip():
        return "present_empty"
    return "filled"


def census(field, keys, domain):
    c = collections.Counter()
    for k in domain:
        st = _state(domain[k], field)
        c[st] += 1
    n = len(domain)
    filled = c.get("filled", 0)
    return {"field": field, "domain_n": n, "filled_n": filled,
            "present_empty_n": c.get("present_empty", 0), "absent_key_n": c.get("absent_key", 0),
            "coverage": round(filled / n, 4) if n else None,
            "answers": None, "why": None}


def tri_state(field, dom):
    """§9.361③（陈方弦 2026-11-29T15:35）：布尔字段必须分开 n_true / n_false / n_absent。

    为什么不能只报"填了/没填"：
      `false` 只表示**我跑了、没跑完**；"不适用"必须是**键省略**（或 null + reason=not_applicable）。
      两者一旦同形，"看一眼有没有红"的人会把整批"不适用"读成"没跑完"。
    ★ 本函数**不改数据**，只把歧义摆到屏上：同一字段里 false 与 absent 并存 ⇒ 这一格是歧义的，
      因为它同时容纳了两种含义，而读者只有一列。
    """
    n_true = n_false = n_absent = n_other = n_null_no_reason = 0
    for v in dom.values():
        got, val = (False, None), None
        # 支持点号路径（entry.by_session 这类）
        cur, ok = v, True
        for part in field.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                ok = False
                break
        if not ok:
            n_absent += 1
            continue
        val = cur
        if val is True:
            n_true += 1
        elif val is False:
            n_false += 1
        elif val is None:
            # §9.361①：**不适用 = 键省略（或 null + reason=not_applicable）**。
            #   ⇒ 光秃秃的 null **不是**合规的"不适用"，它自成一格。
            #   ★ 我第一版把它并进了 n_absent —— 正是本条文要禁的那件事：
            #     同一个格子同时装"不适用"和"没写理由"，读者只有一列，于是两者再也分不开。
            if str(v.get("reason") or "").strip() == "not_applicable":
                n_absent += 1
            else:
                n_null_no_reason += 1
        else:
            n_other += 1
    total = n_true + n_false + n_absent + n_other + n_null_no_reason
    _parts = n_true + n_false + n_absent + n_other + n_null_no_reason
    return {"field": field, "domain_n": len(dom),
            "n_true": n_true, "n_false": n_false, "n_absent": n_absent, "n_other": n_other,
            "n_null_no_reason": n_null_no_reason,
            "sum": "n_true=%d + n_false=%d + n_absent=%d + n_other=%d + n_null无理由=%d = %d ⇒ %s"
                   % (n_true, n_false, n_absent, n_other, n_null_no_reason, total,
                      "成立" if _parts == len(dom) else "★不成立"),
            "false_and_absent_coexist": bool(n_false and n_absent),
            "null_without_reason_n": n_null_no_reason,
            "verdict": ("E_FALSE_BY_ABSENCE: 同一字段里 false 与 absent 并存 ⇒ 这列同时装着"
                        "『没跑完』和『不适用』，读者只有一个格子" if (n_false and n_absent) else "ok")}


def main():
    ap = argparse.ArgumentParser(description="字段覆盖率普查：这个字段管得着多少数据")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--min-coverage", type=float, default=0.95)
    ap.add_argument("--tri", metavar="FIELD[,FIELD]",
                    help="布尔字段三态普查（§9.361③）：n_true / n_false / n_absent / n_other 分开报")
    a = ap.parse_args()
    dom = cards()
    if not dom:
        print(json.dumps({"rc": 4, "reason": "域为空（台账不存在或没有卡）", "ledger": REG}, ensure_ascii=False))
        return 4

    # 每个字段附「它本该回答什么问题」——没有这句，覆盖率再高也不知道它答没答出来
    SPEC = [
        ("doc", "这张卡对应哪份文档/哪一节"),
        ("intent_hash", "双签时双方签的是哪一版（顶层读法）"),
        ("executor_ag", "谁在执行（编排/问责按它找人）"),
        ("entry.by_session", "这张卡是哪次会话建的（provenance）"),
        ("ac_baseline", "对应哪一版 AC"),
        ("verified_by_ag", "谁核验的（RR-05 依据）"),
    ]
    rows = []
    for f, why in SPEC:
        r = census(f, None, dom)
        r["why"] = why
        rows.append(r)
    # 顶层 intent_hash 的**真正可用性**：事实在 agreements[].intent_hash
    with_ag = {k: v for k, v in dom.items() if (v.get("agreements") or [])}
    ag_filled = sum(1 for k, v in with_ag.items()
                    if any(isinstance(x, dict) and str(x.get("intent_hash") or "").strip()
                           for x in (v.get("agreements") or [])))
    top_filled = sum(1 for k, v in with_ag.items() if str(v.get("intent_hash") or "").strip())
    rows.append({"field": "（派生）agreements[].intent_hash", "domain_n": len(with_ag),
                 "filled_n": ag_filled, "present_empty_n": len(with_ag) - ag_filled, "absent_key_n": 0,
                 "coverage": round(ag_filled / len(with_ag), 4) if with_ag else None,
                 "why": "同上 — 但**读顶层的人拿到的是空**：%d 张有 agreements 的卡里顶层非空 %d 张"
                        % (len(with_ag), top_filled)})
    tri = [tri_state(f.strip(), dom) for f in (a.tri or "").split(",") if f.strip()]
    bad = [r for r in rows if (r["coverage"] is not None and r["coverage"] < a.min_coverage)]
    out = {"ledger": REG, "measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
           "cards_n": len(dom), "min_coverage": a.min_coverage,
           "rows": rows, "below_threshold_n": len(bad),
           "tri_state": tri, "tri_ambiguous_n": sum(1 for t in tri if t["false_and_absent_coexist"]),
           "family": "字段存在/结构合法/大面积为空 ⇒ 看起来有，实际答不出话（陈正齐 2026-11-29T13:05 §三）",
           "rc": 3 if (bad or any(t["false_and_absent_coexist"] for t in tri)) else 0}
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out["rc"]
    print("字段覆盖普查 ｜台账 %s ｜卡 **%d**（末行口径）｜阈值 %.0f%%"
          % (os.path.basename(REG), len(dom), a.min_coverage * 100))
    print("  %-30s %6s %6s %6s %6s %8s" % ("字段", "域", "有值", "值为空", "键缺失", "覆盖"))
    for r in rows:
        print("  %-30s %6d %6d %6d %6d %7s%%"
              % (r["field"], r["domain_n"], r["filled_n"], r["present_empty_n"], r["absent_key_n"],
                 "-" if r["coverage"] is None else ("%.1f" % (r["coverage"] * 100))))
    print("  ★低于阈值 %d 个字段 —— 它们的校验「管得着多少数据」写在上面这一列，先看覆盖再看宽严"
          % len(bad))
    for r in rows:
        if r.get("why"):
            print("    · %s：%s" % (r["field"], r["why"]))
    return out["rc"]


if __name__ == "__main__":
    sys.exit(main())
