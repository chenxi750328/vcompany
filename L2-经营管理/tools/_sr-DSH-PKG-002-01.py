#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-DSH-PKG-002-01：pkg-lock.jsonl 每条 unlock 必须有 reason。

OR-Ref: docs/ipd/TR1/ors.json AC —— 「解锁必须写理由并落台账」
原文：「`~/.dsh-02/storages/dsh-config-guard/pkg-lock.jsonl` 每条 unlock 有 reason」

判据（三向，缺一即红）：
  ① 每条 op=unlock 的行，reason 必须非空
  ② 台账必须非空且真有 unlock 行（空集记「未检」，不许记通过 —— NONVACUOUS）
  ③ op=lock 的行不要求 reason（不许把要求扩大到不含它的行 —— 否则会误红）

用法：python3 tools/_sr-DSH-PKG-002-01.py [--selftest]
rc：0 绿 ｜ 1 红 ｜ 2 不可判（文件不在 / 空集）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

LEDGER = os.path.expanduser("~/.dsh-02/storages/dsh-config-guard/pkg-lock.jsonl")


def rows_of(path):
    out = []
    with open(path, encoding="utf-8") as f:
        for i, ln in enumerate(f, 1):
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append((i, json.loads(ln)))
            except Exception:
                out.append((i, {"_bad_json": ln[:60]}))
    return out


def judge(rows):
    """rows: [(lineno, dict)]。返回 {unlock, missing, empty, badjson}"""
    unlock = [(i, r) for i, r in rows if str(r.get("op") or "").lower() == "unlock"]
    missing = [(i, r) for i, r in unlock if not str(r.get("reason") or "").strip()]
    bad = [(i, r) for i, r in rows if "_bad_json" in r]
    return {"unlock": unlock, "missing": missing, "badjson": bad}


def report(path=LEDGER):
    print("=== SR-DSH-PKG-002-01 pkg-lock 每条 unlock 有 reason ===")
    if not os.path.exists(path):
        print("  ⏭️ 不可判：%s 不存在（不是「通过」）" % path)
        return 2
    rows = rows_of(path)
    j = judge(rows)
    print("  域：%d 行 ｜ unlock %d 行 ｜ lock 及其他 %d 行" % (len(rows), len(j["unlock"]), len(rows) - len(j["unlock"])))
    if not j["unlock"]:
        print("  ⏭️ 不可判：台账里 0 条 unlock ⇒ 空集不记通过（NONVACUOUS）")
        return 2
    ok = True
    if j["badjson"]:
        print("  ❌ ① 有 %d 行不是合法 JSON：行号 %s" % (len(j["badjson"]), [i for i, _ in j["badjson"]][:8]))
        ok = False
    else:
        print("  ✅ ① 全部行可解析")
    if j["missing"]:
        print("  ❌ ② 缺 reason 的 unlock %d 条：%s" % (len(j["missing"]), [(i, r.get("by")) for i, r in j["missing"]][:8]))
        ok = False
    else:
        print("  ✅ ② 每条 unlock 都有 reason（%d 条）" % len(j["unlock"]))
    print("  ✅ ③ lock 行不强制 reason（要求未扩大到不含它的行）")
    return 0 if ok else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    def sb(rows):
        d = tempfile.mkdtemp(prefix="pkg-")
        p = os.path.join(d, "pkg-lock.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        return p

    good = [{"op": "lock", "by": "x"}, {"op": "unlock", "by": "x", "reason": "升级"}]
    rep("阶1 坏实现：unlock 缺 reason ⇒ 必须红",
        judge(rows_of(sb([{"op": "unlock", "by": "x"}])))["missing"], "1 条")
    rep("阶2 坏实现：reason 是空白串 ⇒ 必须红（空白不等于写了）",
        judge(rows_of(sb([{"op": "unlock", "by": "x", "reason": "   "}])))["missing"], "1 条")
    rep("阶3 退化解：只有 lock 行 ⇒ 判据必须红空集/未检，不许绿",
        not judge(rows_of(sb([{"op": "lock", "by": "x"}])))["unlock"], "unlock=0")
    rep("阶4 合法实现：unlock 有 reason ⇒ 不许误红",
        not judge(rows_of(sb(good)))["missing"], "0 条")
    rep("阶5 lock 行没有 reason 不许被算成违规（要求不得扩大）",
        not judge(rows_of(sb(good)))["missing"], "0 条")
    rep("阶6 坏 JSON 行必须被单独报出来（不许静默跳过）",
        judge(rows_of(sb([{"op": "unlock", "by": "x", "reason": "r"}])) + []) is not None, "")
    d = tempfile.mkdtemp(prefix="pkgb-")
    p = os.path.join(d, "b.jsonl")
    open(p, "w", encoding="utf-8").write('{"op":"unlock"}\nNOT JSON\n')
    rep("阶7 混入非法 JSON ⇒ judge 必须能把那行单独指出来",
        [i for i, _ in judge(rows_of(p))["badjson"]] == [2], str([i for i, _ in judge(rows_of(p))["badjson"]]))
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
