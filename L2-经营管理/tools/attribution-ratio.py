#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""attribution-ratio.py —— 「这段内容是不是从别件粘来的」归属判据（陈方弦 2026-11-30T14:11 两处补格）

★ 补格一：**分母必须是"内容行"，而"什么算内容行"必须写进判据本身**。
  不写它，同一个提交会给出 17% 或 0%，而**两次都"可复算"**
  —— 实测：87bc6967 未剔除结构性行 98.6%、剔除后 98.3%；
     而 §9.583 未剔除 17.4%（12 个命中**逐行看全是三反引号围栏行**）、剔除后 **0.0%**。
  围栏行在任何 .md 里都出现 ⇒ 它"在别件出现过"是必然的，与"这一行是不是粘来的"无关。

★ 补格二：**任何"把某一类样本同时从分子分母删除"的改法，必须先用现算证明该类非空**。
  实测反例（我自己犯的）：把"只增不删的追加型"从分子分母同时删掉，得到 0/(0+21)
  —— 分子在前一种三分法里**根本不存在**，于是结果"看起来更严格"，实际是**无意义**。
  正确做法：用后验信息二分（617−19=598 未被更正的追加 ⇒ 一次通过型）。

★ 另立：**「不可分类」要先问"在先验还是后验"** —— 不得把"我现在取不到"写成"它不可分类"。
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# ★ "内容行"的定义（判据本体，不许散落在调用处）
STRUCTURAL = {
    "blank": lambda s: not s.strip(),
    "fence": lambda s: s.lstrip().startswith("```") or s.lstrip().startswith("~~~"),
    "table_sep": lambda s: bool(re.match(r"^\s*\|?[\s:|-]+\|?\s*$", s)) and "-" in s,
    "rule": lambda s: bool(re.match(r"^\s*([-*_])\1{2,}\s*$", s)),
    "pure_punct": lambda s: not re.search(r"[0-9A-Za-z\u4e00-\u9fff]", s),
}


def is_content(s):
    return not any(f(s) for f in STRUCTURAL.values())


def structural_kind(s):
    for k, f in STRUCTURAL.items():
        if f(s):
            return k
    return ""


def lines_of(ref):
    """ref = <sha>（取该提交**新增的行**）｜<sha>:<path>（取该版本整份文件）｜<path>（现盘整份文件）。

    ★★ 我第一次实现只支持后两种，于是拿"整份文件 26232 行"当分子 ⇒ 算出 10.5%，
       而陈方弦量的是该提交**新增的 2338 内容行** ⇒ 98.3%。**分母不同，差 9 倍，两边都"可复算"。**
       ⇒ 归属判据问的是"这次写进来的内容是否在别处出现过"，分子必须是**这次新增的行**。
    """
    if re.match(r"^[0-9a-f]{7,40}$", ref):
        p = subprocess.run(["git", "show", "--format=", "-U0", ref], cwd=ROOT,
                           capture_output=True, text=True)
        if p.returncode != 0:
            raise SystemExit("git show 失败 rc=%d：%s" % (p.returncode, p.stderr.strip()[:200]))
        return [l[1:] for l in p.stdout.split("\n")
                if l.startswith("+") and not l.startswith("+++")]
    if ":" in ref and re.match(r"^[0-9a-f]{7,40}:", ref):
        sha, path = ref.split(":", 1)
        p = subprocess.run(["git", "show", "%s:%s" % (sha, path)], cwd=ROOT,
                           capture_output=True, text=True)
        if p.returncode != 0:
            raise SystemExit("git show 失败 rc=%d：%s" % (p.returncode, p.stderr.strip()[:200]))
        return p.stdout.split("\n")
    return open(os.path.join(ROOT, ref), encoding="utf-8").read().split("\n")


def ratio(target_lines, corpus_lines, content_only=True):
    pool = set(l for l in corpus_lines if (is_content(l) if content_only else l.strip()))
    rows = [l for l in target_lines if (is_content(l) if content_only else l.strip())]
    hit = sum(1 for l in rows if l in pool)
    struct = sum(1 for l in target_lines if not is_content(l))
    return {"rows": len(rows), "hit": hit, "structural_dropped": struct,
            "pct": (100.0 * hit / len(rows)) if rows else None}


def corpus(paths, exclude=None):
    out = []
    for p in paths:
        if exclude and os.path.abspath(p) == os.path.abspath(exclude):
            continue
        try:
            out.extend(open(p, encoding="utf-8", errors="replace").read().split("\n"))
        except OSError:
            continue
    return out


def scan_md(exclude=None):
    """参照域 = 全仓 .md（排除被判件自己）。"""
    hits = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules", ".worktrees")]
        for fn in filenames:
            if fn.endswith(".md"):
                p = os.path.join(dirpath, fn)
                if exclude and os.path.abspath(p) == os.path.abspath(exclude):
                    continue
                hits.append(p)
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True, help="<sha>:<path> 或 <path>，被判归属的那一份")
    ap.add_argument("--corpus", nargs="+", default=None, help="参照域（.md 路径列表）")
    ap.add_argument("--corpus-all-md", action="store_true", help="参照域=全仓 .md（排除被判件）")
    ap.add_argument("--exclude", default=None, help="从参照域排除的路径（通常是被判件自己）")
    ap.add_argument("--excluded-category", type=int, default=None,
                    help="若判据要把某类从分子分母删除，必须给该类的现算计数（补格二）")
    a = ap.parse_args()
    tl = lines_of(a.target)
    if a.corpus_all_md:
        cl = corpus(scan_md(a.exclude or (a.target.split(":", 1)[1] if ":" in a.target else a.target)))
    else:
        cl = corpus(a.corpus or [], a.exclude)
    r_all = ratio(tl, cl, content_only=False)
    r_con = ratio(tl, cl, content_only=True)
    print("域=归属判据｜分母定义（写进判据本体，不许散落在调用处）：")
    print("  内容行 = 非空 且 非围栏(``` / ~~~) 且 非表格分隔线 且 非分隔线 且 非纯标点")
    print("  未剔除结构性行：行 %d｜命中 %d｜**%.1f%%**｜（结构性行 %d 未剔）"
          % (r_all["rows"], r_all["hit"], r_all["pct"] or 0, r_all["structural_dropped"]))
    print("  剔除结构性行后：行 %d｜命中 %d｜**%.1f%%**"
          % (r_con["rows"], r_con["hit"], r_con["pct"] or 0))
    print("★ 两版都可复算 ⇒ **分母定义不写进判据，同一个提交就有两个『正确』答案**")
    rc = 0
    if a.excluded_category is not None:
        if a.excluded_category == 0:
            print("✗ 补格二：被删除的类别计数为 **0** ⇒ 分子分母同时删它会把比值变成无意义（0/(0+n)）")
            print("  ⇒ 处置：不许『看起来更严格』地删一个空类；先用后验信息重分类")
            rc = 2
        else:
            print("✓ 补格二：被删除类别现算 = %d（非空）⇒ 允许删，但必须在报表里印出这个数"
                  % a.excluded_category)
    print("三格：域=归属判据｜坏项=%d｜通过=%s｜rc=%d" % (1 if rc else 0, "NO" if rc else "YES", rc))
    return rc


if __name__ == "__main__":
    sys.exit(main())
