#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""带表的报告：正文里的「共 N 支/条/件」必须能在表里数出来 —— 否则它是转述，不是证据。

★ 起因（陈方弦 2026-11-29T04:22 §二，他逐行数了我表里的数）：
  我正文写「4 支的"红"不以断言号表达（3 支以机器码、1 支以外壳 rc=2）」，
  而按我自己的表：「有机器码的」4 支、「红而不以断言号表达的」3 支 —— **两个集合被一句话混了。**
  > 铁句：表格是证据，而正文里的"共 N 支"是转述 —— 转述的每一次都不该被相信，
  >      它与表格差一个数的方式是无声的。
  ⇒ 判据（他落）：凡带表的报告，正文里不许再出现"共 N 支/N 条"这类数；
    要说话就写「见上表」；必须给数的，由程序从表里算并打在同一行（附 blob= 与 ts=）。

本件做后一条：把表支持的**候选数**都算出来（单列取值、单列为空/非空，以及两列合取），
正文里的 N 若不落在候选集里 ⇒ 红。

★ 本件的边界（自捕 2026-11-29T05:10，必须写在文档里）：
  **它抓「表里数不出来的数」，抓不到「每个数都数得出来、但两个集合被一句话混了」。**
  我原来那句正是后者：4 支（红?==红）与 3 支（红且断言号空）各自都数得出来，
  错的是把两个集合合成一句 ⇒ 这一层只能靠人读，或靠"正文必须写出谓词"的文体约束，
  不许假装已机判。

用法：
  python3 tools/table-prose-count-check.py --file <报告.md>
  python3 tools/table-prose-count-check.py --selftest
退出码：0 无发现｜3 有发现｜4 没有表或没有正文计数（不可判）｜64 用法错
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

UNIT = "支|条|件|行|张|项|处|格|类"
PROSE = re.compile(r"共\s*(\d+)\s*(?:%s)" % UNIT)


def tables(text):
    """把 markdown 表切成 [{header:[...], rows:[[...], ...]}]（连续以 | 开头的行算一张表）。"""
    out, cur = [], None
    for ln in text.split("\n"):
        s = ln.strip()
        if s.startswith("|") and s.count("|") >= 2:
            cells = [c.strip() for c in s.strip("|").split("|")]
            if cur is None:
                cur = {"header": cells, "rows": []}
            elif all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells):
                continue      # 分隔行
            else:
                cur["rows"].append(cells)
        elif cur is not None:
            out.append(cur)
            cur = None
    if cur is not None:
        out.append(cur)
    return out


def candidates(tbls):
    """表能支持的候选数：行数、以及每一列各取值的出现次数（含列级"-"行数）。"""
    cands = {}
    for t in tbls:
        n = len(t["rows"])
        cands.setdefault(n, []).append("总行数 %d" % n)
        ncol = len(t["header"])
        for j in range(ncol):
            vals = [r[j] if j < len(r) else "" for r in t["rows"]]
            for v in set(vals):
                if v == "":
                    continue
                cnt = sum(1 for x in vals if x == v)
                label = "列「%s」== %r 的行数 %d" % (t["header"][j] if j < len(t["header"]) else j, v, cnt)
                cands.setdefault(cnt, []).append(label)
            dash = sum(1 for x in vals if x in ("-", "—", ""))
            if dash:
                cands.setdefault(dash, []).append("列「%s」为空/— 的行数 %d"
                                                  % (t["header"][j] if j < len(t["header"]) else j, dash))
        # ★ 交叉谓词：正文的多数计数是**合取**（如「红且没有断言号」）——
        #   只数单列会把"两个集合被一句话混了"漏过去（我原来那格正是如此）。
        for j in range(ncol):
            for k in range(ncol):
                if j >= k:
                    continue
                for pv in ("eq", "empty", "nonempty"):
                    for v in sorted({(r[j] if j < len(r) else "") for r in t["rows"]}):
                        if pv == "eq":
                            sel = lambda r, v=v, j=j: (r[j] if j < len(r) else "") == v
                            lab = "「%s」== %r" % (t["header"][j], v)
                        elif pv == "empty":
                            sel = lambda r, j=j: (r[j] if j < len(r) else "") in ("-", "—", "")
                            lab = "「%s」为空/—" % t["header"][j]
                        else:
                            sel = lambda r, j=j: (r[j] if j < len(r) else "") not in ("-", "—", "")
                            lab = "「%s」非空" % t["header"][j]
                        for qv in ("eq", "empty", "nonempty"):
                            for w in sorted({(r[k] if k < len(r) else "") for r in t["rows"]}):
                                if qv == "eq":
                                    sel2 = lambda r, w=w, k=k: (r[k] if k < len(r) else "") == w
                                    lab2 = "「%s」== %r" % (t["header"][k], w)
                                elif qv == "empty":
                                    sel2 = lambda r, k=k: (r[k] if k < len(r) else "") in ("-", "—", "")
                                    lab2 = "「%s」为空/—" % t["header"][k]
                                else:
                                    sel2 = lambda r, k=k: (r[k] if k < len(r) else "") not in ("-", "—", "")
                                    lab2 = "「%s」非空" % t["header"][k]
                                cnt = sum(1 for r in t["rows"] if sel(r) and sel2(r))
                                if cnt:
                                    cands.setdefault(cnt, []).append(
                                        "%s 且 %s ⇒ %d" % (lab, lab2, cnt))
    return cands


def check(text):
    tbls = tables(text)
    c = candidates(tbls)
    hits, bad = [], []
    for i, ln in enumerate(text.split("\n"), 1):
        if ln.strip().startswith("|"):
            continue          # 表格行本身不是转述
        for m in PROSE.finditer(ln):
            n = int(m.group(1))
            rec = {"line": i, "n": n, "text": ln.strip()[:120],
                   "supported_by": c.get(n, [])[:4]}
            (hits if n in c else bad).append(rec)
    out = {"rc": 0, "tables_n": len(tbls),
           "table_rows": [len(t["rows"]) for t in tbls],
           "candidate_counts": sorted(c),
           "prose_counts": hits + bad,
           "unsupported": bad}
    if not tbls:
        out.update(rc=4, code="E_NO_TABLE", why="没有表 ⇒ 这条判据不可判（不是「没问题」）")
    elif not (hits or bad):
        out.update(rc=4, code="E_NO_PROSE_COUNT", why="有表但正文没给数 ⇒ 无需判")
    elif bad:
        out.update(rc=3, code="E_PROSE_COUNT_UNSUPPORTED",
                   why="正文里的数在表里数不出来 ⇒ 那是转述，不是证据；改写成「见上表」，"
                       "或由程序从表里算并把 blob= / ts= 打在同一行")
    else:
        # ★ 诚实标记（本件的边界）：小表里几乎每个整数都能被某个合取数出来 ⇒
        #   "数得出来"不等于"这句话说的就是那个集合"。这里只把可达标签交出来，交给人核谓词。
        out.update(code="OK", why="正文的每个数都能在表里数出来（不等于谓词一致 —— 见 advisory）",
                   advisory=[{"line": h["line"], "n": h["n"], "supported_by": h["supported_by"]} for h in hits])
    out["stamp"] = _judge_stamp(__file__).strip("｜")
    return out


def selftest():
    ok = bad_n = 0

    def chk(name, cond, detail=""):
        nonlocal ok, bad_n
        if cond:
            ok += 1
            print("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad_n += 1
            print("❌ %s｜%s" % (name, detail))

    # ★ 真实事故原样复现：13 支表 + 正文「共 4 支…（3 支以机器码、1 支以外壳 rc=2）」
    tbl = ("| 支 | applied | 红? | 断言号 | 机器码 |\n"
           "|---|---|---|---|---|\n"
           "| dup_summary_same | true | 红 | - | E_WITNESS_MISMATCH |\n"
           "| spacey_summary | true | 红 | §二 | E_WITNESS_MISMATCH |\n"
           "| indent_sentinel | true | 红 | §二 | E_SENTINEL_MISPLACED |\n"
           "| summary_early | true | 红 | - | E_COUNT_DIVERGENCE |\n"
           "| rename_summary | true | 绿 | - | - |\n"
           "| syntax_error | false | - | - | - |\n")
    # ★ 注意这条断言的口径（自捕 05:10）：我第一版想用它证明"4 支"能被判掉 ——
    #   实测不能：**表里 4 支「红」是真的（红? 列 == 红 共 4 行）**，
    #   我那句话的错不在数，在**把两个集合（红且无断言号=3 / 有机器码=4）合成一句**。
    #   ⇒ 本判据只能抓"表里数不出来的数"；"每个数都数得出来但集合被混了"抓不到，必须写进文档。
    r1 = check(tbl + "\n共 99 支未施加（applied=false）\n")
    r1b = check(tbl + "\n共 4 支未施加（applied=false）\n")
    r2 = check(tbl + "\n共 6 支行数（见上表）\n")
    r3 = check("没有表的正文：共 4 支\n")
    chk("① 正文「99 支」在表里数不出来（候选最大 6）⇒ rc=3",
        r1["rc"] == 3 and r1["code"] == "E_PROSE_COUNT_UNSUPPORTED",
        "candidates=%r" % (r1["candidate_counts"],))
    chk("①b **诚实标记**：4 这个数在合取空间里可达（红?==红 且 applied==true ⇒ 4）⇒ 判据不出红，只给可达标签",
        r1b["rc"] == 0 and bool(r1b.get("advisory")),
        "advisory 条数=%d" % len(r1b.get("advisory") or []))
    chk("② 对照：正文的数能在表里数出来 ⇒ rc=0（判据不是只会说坏）",
        r2["rc"] == 0 and r2["code"] == "OK", "n=6 命中总行数")
    chk("③ 反事实：没有表 ⇒ rc=4 E_NO_TABLE（不可判，不是「没问题」）",
        r3["rc"] == 4 and r3["code"] == "E_NO_TABLE", r3["code"])
    chk("④ 表格行本身不算转述（否则每行数都会被判）",
        not [x for x in r2["prose_counts"] if x["line"] <= 7], "%d 处正文计数" % len(r2["prose_counts"]))
    print("##TPC_DONE ok=%d bad=%d%s" % (ok, bad_n, _judge_stamp(__file__)))
    return 0 if bad_n == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--file")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.file:
        print("用法：--file <报告.md> 或 --selftest", file=sys.stderr)
        return 64
    r = check(open(a.file, encoding="utf-8", errors="ignore").read())
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
