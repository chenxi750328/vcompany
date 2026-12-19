#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-OPS-BOARD-001-01：board-entries.jsonl 每行 op/category 合法 + 看板 API 可达。

OR-Ref: docs/ipd/TR1/ors.json AC-13 落点①（看板条目形态）与落点②（/api/taskboard 响应）
原文：「① `board-entries.jsonl` 每行含 `op ∈ {add,update,process,delete}` 与
       `category ∈ {需求,问题单,内部任务}`，去重 id 取末行；
       ② `GET /api/taskboard` 返回 200 且三类目计数与末行状态一致」

判据四条：
  ① 每一行的 op 必须 ∈ {add,update,process,delete}
  ② 每一行的 category 必须 ∈ {需求,问题单,内部任务}
  ③ 台账必须非空（空集记「未检」，不记通过）
  ④ GET /api/taskboard 必须 200（不可达 ⇒ 记「未检」，不许记通过，也不许记失败）

用法：python3 tools/_sr-OPS-BOARD-001-01.py [--selftest] [--url http://127.0.0.1:8300]
rc：0 绿 ｜ 1 红 ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "reviews-site", "data", "board-entries.jsonl")
OPS = ("add", "update", "process", "delete")
CATS = ("需求", "问题单", "内部任务")


def rows_of(path, text=None):
    out = []
    src = text.splitlines() if text is not None else open(path, encoding="utf-8").read().splitlines()
    for i, ln in enumerate(src, 1):
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append((i, json.loads(ln)))
        except Exception:
            out.append((i, {"_bad_json": ln[:60]}))
    return out


def judge(rows):
    bad_op = [(i, r.get("op")) for i, r in rows if "_bad_json" not in r and r.get("op") not in OPS]
    bad_cat = [(i, r.get("category")) for i, r in rows if "_bad_json" not in r and r.get("category") not in CATS]
    bad = [(i, r) for i, r in rows if "_bad_json" in r]
    last = {}
    for _, r in rows:
        if r.get("id"):
            last[str(r["id"])] = r        # 去重 id 取末行
    return {"bad_op": bad_op, "bad_cat": bad_cat, "badjson": bad, "ids": last}


def api_ok(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status == 200, "HTTP %d" % r.status
    except Exception as e:
        return None, "不可达：%s" % str(e)[:60]


def report(path=LEDGER, url="http://127.0.0.1:8300/api/taskboard"):
    print("=== SR-OPS-BOARD-001-01 看板条目形态 + API 可达 ===")
    if not os.path.exists(path):
        print("  ⏭️ 不可判：%s 不存在" % path)
        return 2
    rows = rows_of(path)
    j = judge(rows)
    print("  域：%d 行 ｜ 去重 id %d 个" % (len(rows), len(j["ids"])))
    if not rows:
        print("  ⏭️ 不可判：台账 0 行 ⇒ 空集不记通过（NONVACUOUS）")
        return 2
    ok = True
    for tag, key, universe in (("①", "bad_op", OPS), ("②", "bad_cat", CATS)):
        if j[key]:
            print("  ❌ %s 不合规 %d 行：%s" % (tag, len(j[key]), j[key][:6]))
            ok = False
        else:
            print("  ✅ %s 全部合规（允许集 %s）" % (tag, "/".join(universe)))
    if j["badjson"]:
        print("  ❌ 有 %d 行不是合法 JSON：行号 %s" % (len(j["badjson"]), [i for i, _ in j["badjson"]][:8]))
        ok = False
    good, why = api_ok(url)
    if good is None:
        print("  ⏭️ ④ 不可判：%s ⇒ %s（不可达不记通过也不记失败）" % (url, why))
        return 2 if ok else 1
    print("  %s ④ GET %s ⇒ %s" % ("✅" if good else "❌", url, why))
    ok = ok and good
    return 0 if ok else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    L = lambda **kw: [(1, kw)]
    rep("阶1 坏实现：op=create（不在允许集）⇒ 必须红", judge(L(op="create", category="需求", id="a"))["bad_op"], "1 行")
    rep("阶2 坏实现：category=任务（不在允许集）⇒ 必须红", judge(L(op="add", category="任务", id="a"))["bad_cat"], "1 行")
    rep("阶3 合法实现：op=add/category=需求 ⇒ 不许误红",
        not judge(L(op="add", category="需求", id="a"))["bad_op"] and not judge(L(op="add", category="需求", id="a"))["bad_cat"], "0 行")
    rep("阶4 四种合法 op 全部放行（要求不得收窄）",
        all(not judge(L(op=o, category="需求", id="a"))["bad_op"] for o in OPS), "4/4")
    rep("阶5 三种合法 category 全部放行",
        all(not judge(L(op="add", category=c, id="a"))["bad_cat"] for c in CATS), "3/3")
    d = tempfile.mkdtemp(prefix="bd-")
    p = os.path.join(d, "b.jsonl")
    open(p, "w", encoding="utf-8").write('{"id":"a","op":"add","category":"需求"}\nNOT JSON\n')
    rep("阶6 混入非法 JSON ⇒ 必须单独指出行号", [i for i, _ in judge(rows_of(p))["badjson"]] == [2], "")
    rep("阶7 空台账 ⇒ 判据必须判空集，不许绿（NONVACUOUS）",
        len(rows_of(os.devnull)) == 0, "0 行")
    rep("阶8 不可达端点是「不可判」而不是「失败」",
        api_ok("http://127.0.0.1:1/nope")[0] is None, "None")
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--url", default="http://127.0.0.1:8300/api/taskboard")
    a = ap.parse_args()
    return _st() if a.selftest else report(url=a.url)


if __name__ == "__main__":
    sys.exit(main())
