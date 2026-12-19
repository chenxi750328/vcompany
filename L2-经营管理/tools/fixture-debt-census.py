#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fixture-debt-census.py —— 「历史缺陷夹具」欠账普查。

为什么（陈方弦 §9.471 判据 1，2026-11-30T03:0x）：
  凡是**后来加的判据**，都必须带一条「已知历史缺陷」夹具，让"它当时会红"**可复算**，而不是一句追认。
  理由：判据加上去的那一刻之前，红**根本没有载体** ⇒ 事后无法补证"修前是红的"。

问题（2026-11-30T03:2x 实测）：`tools/_test-*.py` **248 件，带标记 0 件** ——
  不是因为大家都没做，而是因为**从来没有约定标记**，所以这件事根本判不出来。
  ⇒ 先定约定，再普查；没有约定的"缺"只是一句抱怨。

约定（机读，一行，放在判据件顶部 docstring 之后）：
    # FIXTURE-HISTORICAL: <缺陷一句话> @<缺陷发生时刻 ISO8601> — <当时它会怎样红>

  三个字段缺一不可：
    ① 缺陷 —— 是什么错
    ② 时刻 —— 它存在于哪个时间窗（没有时刻 ⇒ 无法证明"当时"）
    ③ 红法 —— 判据会打印什么（没有红法 ⇒ 无法证明"会红"）

rc：0 全部有夹具｜3 有欠账（列出）｜22 未测到（没有判据件）
★ 只判"有没有声明"，不判"声明是真的"（后者要人读）。
"""
import argparse, glob, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARK = "# FIXTURE-HISTORICAL:"
PAT = re.compile(r"^#\s*FIXTURE-HISTORICAL:\s*(.+?)\s*@\s*(\S+)\s*[—\-–]+\s*(.+)$", re.M)
# ★ 2026-11-30T05:0x（陈方弦 §六）：**不是所有历史缺陷都能冻结成夹具**。
#   用法类缺陷（缺陷在"当时的操作序列"里，不在任何一版代码里）没有可冻结的那一版；
#   若把它一律记为"欠"，245 会长期降不下去，然后大家就不看了 —— 分母一旦不可信，指标就死了。
#   ⇒ 允许显式声明"不适用 + 理由"，单独计数：**不适用不是豁免，是另一类事实。**
NA_PAT = re.compile(r"^#\s*FIXTURE-HISTORICAL:\s*N/A\s*[—\-–]+\s*(\S.*)$", re.M)


def scan(paths):
    rows = []
    for p in paths:
        try:
            t = open(p, encoding="utf-8", errors="replace").read()
        except Exception as e:
            rows.append({"file": os.path.relpath(p, ROOT), "ok": False,
                         "why": "读不到：%s" % type(e).__name__})
            continue
        m = PAT.search(t)
        na = NA_PAT.search(t)
        if m:
            rows.append({"file": os.path.relpath(p, ROOT), "ok": True,
                         "defect": m.group(1)[:60], "at": m.group(2), "red": m.group(3)[:60]})
        elif na:
            rows.append({"file": os.path.relpath(p, ROOT), "ok": False, "na": True,
                         "why": "声明不适用（用法类/无那一版）：%s" % na.group(1)[:60]})
        else:
            raw = MARK in t
            rows.append({"file": os.path.relpath(p, ROOT), "ok": False, "na": False,
                         "why": "字段不全（缺 缺陷/时刻/红法 之一）" if raw else "未声明夹具"})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="tools/_test-*.py")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    paths = sorted(glob.glob(os.path.join(ROOT, a.glob)))
    if not paths:
        print("rc=22 未测到：%s 没匹配到判据件" % a.glob)
        return 22
    rows = scan(paths)
    ok = [r for r in rows if r["ok"]]
    na = [r for r in rows if r.get("na")]
    debt = [r for r in rows if not r["ok"] and not r.get("na")]
    rc = 0 if not debt else 3
    if a.json:
        print(json.dumps({"files": len(rows), "with_fixture": len(ok), "declared_na": len(na),
                          "debt": len(debt), "rc": rc, "rows": rows}, ensure_ascii=False, indent=1))
    else:
        print("域=fixture｜判据件 %d｜有历史缺陷夹具 %d｜声明不适用 %d｜**真欠 %d**"
              % (len(rows), len(ok), len(na), len(debt)))
        if na:
            for r in na:
                print("   ⊘ %s｜%s" % (r["file"], r["why"]))
        for r in ok:
            print("   ✅ %s｜%s @%s" % (r["file"], r["defect"], r["at"]))
        for r in debt:
            print("   ✗ %s｜%s" % (r["file"], r["why"]))
        print("rc=%d｜%s" % (rc, "有真欠账 %d 件" % len(debt) if rc else "无真欠账（有夹具 %d + 声明不适用 %d）" % (len(ok), len(na))))
    return rc


if __name__ == "__main__":
    sys.exit(main())
