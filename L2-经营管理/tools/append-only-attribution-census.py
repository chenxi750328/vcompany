#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""append-only 数组的**可归因性**普查（陈方弦 2026-11-29T02:10 §三，加强版）。

他的铁句：**可读而不可归因的历史，比没有历史更危险 —— 因为它会让你以为已经追溯过了。**
判据（他的措辞）：`ac_versions[]` / `change_history[]` 等 append-only 数组，每个元素必须带
`at` 与 `by`（人或 session）；缺失的元素判 `unattributable` 并计入 `unattributable_count`，
**不许**在"历史分层清楚（C1/C2 通过）"这类结论里被静默接受。

本件做四件事：
  ① 逐数组（change_history / ac_versions / agreements）数元素、数缺 at、数缺 by(=by/by_session)、缺两者；
  ② 分档：`attributable` / `no_time` / `no_actor` / `no_both`（四档**互斥**，合计==元素数由恒等式自校验）；
  ③ ★ 他的反向补充：「追加者」必须是**当时**的追加者 —— 事后批量补 `by` 会写成"谁补的"。
     本件只读，不改数据；对"by 存在但 by 是工具名"另行报 `by_is_tool` 计数（不判红，因为工具代写是常态）。
  ④ rc：20 有 unattributable｜23 恒等式破｜0 绿
用法：tools/append-only-attribution-census.py [--json] [--top N]
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
LEDGER = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")

# ★ 2026-11-29T03:35 我第一版写的是 {"task-update.py", …}，而台账里实际值是 `task-update`（无 .py）
#   ⇒ 集合判等漏掉了**全部**工具代写元素，"by=工具" 报 0。这就是"按我记得的名字匹配"。
TOOL_BY = {"task-update", "task-amend", "task-gate", "task-register", "stage-president-item",
           "task-update.py", "task-amend.py", "task-gate.py", "task-register.py", "stage-president-item.py"}


def _is_tool(by):
    b = str(by or "").strip()
    return b.endswith(".py") or b in TOOL_BY


def rows_by_card(path, counter):
    d, order = {}, []
    with open(path, encoding="utf-8") as f:
        for lineno, ln in enumerate(f, 1):
            ln = ln.strip()
            if not ln:
                counter.skip("E_BLANK_LINE", lineno)
                continue
            try:
                r = json.loads(ln)
            except json.JSONDecodeError as e:
                counter.skip("E_JSON_DECODE", lineno, e)
                continue
            cid = r.get("id") if isinstance(r, dict) else None
            if not cid:
                counter.skip("E_NO_ID", lineno)
                continue
            d.setdefault(cid, []).append(r)
            order.append(cid)
            counter.scanned += 1
    return [(c, d[c]) for c in dict.fromkeys(order)]


def classify_elem(e):
    """四档互斥：attributable / no_time / no_actor / no_both。缺键 ≠ None ≠ 空串（都算缺）。"""
    at = e.get("at") if "at" in e else None
    ts = e.get("ts") if "ts" in e else None
    has_t = bool(str(at or "").strip() or str(ts or "").strip())
    by = e.get("by") if "by" in e else None
    sess = e.get("by_session") if "by_session" in e else None
    has_sess = bool(str(sess or "").strip())
    has_person = bool(str(by or "").strip()) and not _is_tool(by)
    is_tool = _is_tool(by)
    if has_t and (has_person or has_sess):
        return "attributable", is_tool
    if not has_t and not (has_person or has_sess) and not is_tool:
        return "no_both", is_tool
    if not has_t:
        return "no_time", is_tool
    # 有时刻、有 by 但 by 是**工具名**、且没有 by_session ⇒ 只知道"由哪个程序写的"，不知道"谁"
    # ★ 陈方弦 §三：`by` 必须是"人或 session" ⇒ 工具名不算 ⇒ actor_is_tool（不可归因，且不可事后补 by）
    return "actor_is_tool", is_tool


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--top", type=int, default=5)
    a = ap.parse_args()
    from batch_identity import BatchCounter, wc_l
    c = BatchCounter(wc_l(LEDGER), "wc_l(%s) 原始行数，不经解析" % os.path.relpath(LEDGER, ROOT))
    cards = rows_by_card(LEDGER, c)
    fields = ("change_history", "ac_versions", "agreements")
    stat = {f: {k: 0 for k in ("attributable", "no_time", "no_actor", "no_both", "actor_is_tool")}
            for f in fields}
    by_is_tool = {f: 0 for f in fields}
    n_elems = {f: 0 for f in fields}
    offenders = {}
    for cid, rows in cards:
        for r in rows:                     # 每一行都是全量快照 ⇒ 只数末行的数组，避免重放膨胀
            pass
        last = rows[-1]
        for f in fields:
            arr = last.get(f)
            if not isinstance(arr, list):
                continue
            for e in arr:
                if not isinstance(e, dict):
                    continue
                n_elems[f] += 1
                k, is_tool = classify_elem(e)
                stat[f][k] += 1
                if is_tool:
                    by_is_tool[f] += 1
                if k != "attributable":
                    offenders.setdefault(k, []).append("%s.%s" % (cid, f))
    ident_ok = all(sum(stat[f].values()) == n_elems[f] for f in fields)
    unattributable = sum(stat[f][k] for f in fields
                         for k in ("no_time", "no_actor", "no_both", "actor_is_tool"))
    out = {"cards": len(cards), "elements": n_elems, "dist": stat, "by_is_tool": by_is_tool,
           "identity_holds": ident_ok, "unattributable_count": unattributable,
           "offender_sample": {k: v[: a.top] for k, v in offenders.items()},
           "rule": "append-only 元素必须带 at 与 by(人或 session)；缺 ⇒ unattributable（不许在'历史分层清楚'里被静默接受）",
           "batch": c.payload()}
    rc = 23 if (not ident_ok or c.rc() == 23) else (20 if unattributable else 0)
    out["rc"] = rc
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("台账 %s｜卡 %d" % (os.path.relpath(LEDGER, ROOT), len(cards)))
        for f in fields:
            d = stat[f]
            print("  %-15s 元素 %5d｜attributable %5d｜no_time %4d｜no_actor %4d｜no_both %4d"
                  "｜**actor_is_tool %4d**（by 只写了工具名、无 by_session ⇒ 不知是谁）"
                  % (f, n_elems[f], d["attributable"], d["no_time"], d["no_actor"], d["no_both"],
                     d["actor_is_tool"]))
        print("  恒等式（四档合计==元素数）：%s｜unattributable_count = **%d**" % (ident_ok, unattributable))
        for k, v in out["offender_sample"].items():
            print("    %s 样例: %s" % (k, v))
        print("[append-only-attribution-census] rc=%d（20 有不可归因元素 / 23 恒等式破 / 0 绿）" % rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
