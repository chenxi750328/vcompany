#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""contract-count.py —— 「条头」到底怎么数：四种定义一次跑完，谁引用都得报用的是哪种。

为什么（2026-11-30T03:2x，与陈方弦对账）：
  同一个 rev（4055cb27，25528 行）、同一份内容，我们两人得出 469/453 与 487/465 两组数，
  **两个都对** —— 因为「条头」这个词从来没被定义过。
  ⇒ 争议不在数，在定义。⇒ 把定义做成可执行的开关，引用时必带 `--def`。

四种定义（互相独立，可组合）：
  --fence include|strip   是否把 ``` 代码块**内部**的标题行算进去
  --sub   count|skip      是否把 `#### 9.116(h)` 这类**子条**（括号后缀）算进去
  --dedupe none|id        条头按出现次数数，还是按 id 去重后数

陈方弦实测的四组（4055cb27）：
  A strip+skip  → 469 / 453
  B include+skip→ 484 / 465
  C strip+count → 472 / 456
  D include+count→487 / 468

rc：0 正常｜22 未测到（取不到 rev / 文件不存在）
"""
import argparse, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT = "reports/predicates/判据件契约_V1.md"
# 条头：标题行 + 9.<数字>，允许「§」前缀
HEAD = re.compile(r"^\s*#{2,6}\s*(?:§)?\s*(9\.\d+[a-z]?)\s*([（(][^）)]{0,8}[）)])?")


def load(rev, path):
    if rev:
        p = subprocess.run(["git", "-C", ROOT, "show", "%s:%s" % (rev, path)],
                           capture_output=True, text=True)
        if p.returncode != 0:
            return None, p.stderr.strip()
        return p.stdout, "%s:%s" % (rev, path)
    fp = os.path.join(ROOT, path)
    if not os.path.exists(fp):
        return None, "文件不存在：%s" % path
    return open(fp, encoding="utf-8").read(), "工作区:%s" % path


SUBID = "base"


def count(text, fence="strip", sub="skip", dedupe="none"):
    ids, in_fence = [], False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        m = HEAD.match(line)
        if not m:
            continue
        if in_fence and fence == "strip":
            continue
        is_sub = bool(m.group(2))
        if is_sub and sub == "skip":
            continue
        # 子条身份：`9.116(h)` 算独立 id 还是折回 9.116 —— 这是第三个必须声明的定义
        ids.append(m.group(1) + (m.group(2) or "" if (m.group(2) and SUBID == "distinct") else ""))
    n_raw = len(ids)
    n_uniq = len(set(ids))
    # ★★ 2026-11-30T05:2x（陈方弦 §三追问）：「重复号」是一名两量：
    #   dup_ids  = 出现 >1 次的 id 个数（"有 12 个号重了"）
    #   dup_rows = Σ(v−1)，即多出来的行数（"多算了 16 行"）
    #   同一份语料上，陈方思报 16、陈方弦报 12 —— 两个都对他俩各自的口径，因为口径没写。
    #   ⇒ 本工具**同时印两个数**，并在字段名里写死语义（不允许再出现"重复号"这种一名两量）。
    from collections import Counter as _C
    _c = _C(ids)
    dup_ids = sum(1 for v in _c.values() if v > 1)
    dup_rows = sum(v - 1 for v in _c.values() if v > 1)
    n = n_uniq if dedupe == "id" else n_raw
    return n, n_raw, n_uniq, dup_ids, dup_rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rev", help="git rev（如 4055cb27）；不给则读工作区")
    ap.add_argument("--path", default=DEFAULT)
    ap.add_argument("--def", dest="d", choices=["A", "B", "C", "D", "all"], default="all",
                    help="A=strip+skip B=include+skip C=strip+count D=include+count")
    ap.add_argument("--dedupe", choices=["none", "id"], default="none")
    ap.add_argument("--subid", choices=["base", "distinct"], default="base",
                    help="子条 9.116(h) 折回 9.116(base) 还是算独立 id(distinct)")
    a = ap.parse_args()
    global SUBID
    SUBID = a.subid
    text, src = load(a.rev, a.path)
    if text is None:
        print("rc=22 未测到：%s" % src)
        return 22
    print("源：%s｜行数 %d" % (src, len(text.splitlines())))
    defs = {"A": ("strip", "skip"), "B": ("include", "skip"),
            "C": ("strip", "count"), "D": ("include", "count")}
    want = list(defs) if a.d == "all" else [a.d]
    for k in want:
        f, s = defs[k]
        n, raw, uniq, dup_ids, dup_rows = count(text, f, s, a.dedupe)
        # ★ 既有那行**一个字不动**：有人按字段序解析它（含我的判据件），
        #   往行尾追加字段会让解析器读成 "453｜重复号 12 个…" 然后 int() 炸掉 —— 我改的时候就这样炸了一次。
        #   ⇒ 新增读数另起一行；判据：**给一行加字段，等于改它的接口。**
        print("  %s（fence=%s, sub=%s, subid=%s, dedupe=%s）⇒ 条头 %d｜原始行 %d｜唯一 %d"
              % (k, f, s, a.subid, a.dedupe, n, raw, uniq))
        print("      ↳ 重复号 %d 个｜多出 %d 行（dup_ids / dup_rows：一名两量，两个都印）"
              % (dup_ids, dup_rows))
        # ★ VP 2026-11-30T07:45：**另起一行只是第一步，解析方不跟着改，第一天就炸**。
        #   ⇒ 键名带版本：旧解析器读 `dup_ids` 读不到（红），而不是读到 `dup_ids_v2` 的值再 int() 炸（静默）。
        #   判据：**读不到会红，读错会静默——静默比红贵。**
        print("      dup_ids_v2=%d dup_rows_v2=%d" % (dup_ids, dup_rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
