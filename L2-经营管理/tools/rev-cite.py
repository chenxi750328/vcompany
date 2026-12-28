#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""引用单元里的 rev 必须**带类型**（陈方思 2026-11-29T12:42 §一）。

现场：我给她的对账件里写「按 `_judge_guard.py@137fb218`」，她回「这张表最后提交是 fa30c270，不是 137fb218」。
  复算：`git cat-file -t 137fb218` ⇒ **fatal: Not a valid object name**；
        而 `sha256sum` 前 8 位正是 `137fb218` ⇒ 它是**工作区文件哈希**，不是 commit。
⇒ 同一个 8 位十六进制，可能是 commit / tree / blob / 工作区哈希 —— 四者不同物，
  **不写类型就等于让读者去猜**；而猜错的后果是"引用对象"整条错（她按 commit 去核，核不到）。

用法：
  python3 tools/rev-cite.py check 137fb218            # 判定类型
  python3 tools/rev-cite.py lint <file> [<file>...]   # 扫裸十六进制（无类型前缀且不是 git 对象）
  python3 tools/rev-cite.py citation <path>           # 给出带类型的引用串（可直接贴进证据）
退出码：0 全部可判且合规 / 3 存在未声明类型且非 git 对象的 token（FINDINGS）/ 4 无可扫内容
"""
import argparse
import json
import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TYPES = ("commit", "tree", "blob", "tag")
PREFIXES = ("commit:", "tree:", "blob:", "sha256:", "tag:")
TOKEN = re.compile(r"(?<![0-9a-fA-F])([0-9a-f]{7,40})(?![0-9a-fA-F])")


def git_type(tok):
    """返回 git 对象类型；解析不出返回 ""（**不猜**）。"""
    try:
        r = subprocess.run(["git", "cat-file", "-t", tok], cwd=BASE,
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (r.stdout or "").strip() if r.returncode == 0 else ""


def sha256_prefixes(path, n=8):
    """该文件工作区哈希前缀（毫秒级即可：只算一遍）。"""
    import hashlib
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:n]
    except OSError:
        return ""


def classify(tok, files=None):
    """→ (kind, detail)。kind ∈ commit/tree/blob/tag / worktree_sha256 / unknown。"""
    t = git_type(tok)
    if t in TYPES:
        return t, "git cat-file -t %s ⇒ %s" % (tok, t)
    for p in (files or []):
        if sha256_prefixes(p, len(tok)) == tok.lower():
            return "worktree_sha256", "与 %s 的工作区 sha256 前 %d 位相同" % (p, len(tok))
    return "unknown", "不是 git 对象，也不是给定文件的工作区哈希 ⇒ 不可判"


def lint_text(txt, files=None):
    """找出**裸 token**（无类型前缀）且不可判的引用。返回问题列表。"""
    problems = []
    for m in TOKEN.finditer(txt):
        tok = m.group(1)
        start = max(0, m.start() - 8)
        ctx = txt[start:m.end() + 2]
        if any(p in txt[max(0, m.start() - len(p)):m.start()] for p in PREFIXES):
            continue
        kind, detail = classify(tok, files)
        if kind == "unknown":
            problems.append({"token": tok, "kind": kind, "detail": detail,
                             "context": ctx.replace("\n", " ")[:120]})
    return problems


def main():
    ap = argparse.ArgumentParser(description="rev 引用必须带类型（commit/tree/blob/sha256）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("token")
    c.add_argument("--file", action="append", default=[])
    l = sub.add_parser("lint")
    l.add_argument("files", nargs="+")
    l.add_argument("--json", action="store_true")
    ci = sub.add_parser("citation")
    ci.add_argument("path")
    a = ap.parse_args()

    if a.cmd == "check":
        kind, detail = classify(a.token, a.file)
        print(json.dumps({"token": a.token, "kind": kind, "detail": detail,
                          "requires_prefix": kind in ("worktree_sha256", "unknown"),
                          "suggest": ("sha256:%s" % a.token) if kind == "worktree_sha256" else ""},
                         ensure_ascii=False))
        return 0 if kind != "unknown" else 3

    if a.cmd == "citation":
        t = git_type("HEAD")
        h = sha256_prefixes(a.path, 12)
        print(json.dumps({"path": a.path, "worktree_sha256_12": h,
                          "cite_as": "%s@sha256:%s（工作区）" % (os.path.basename(a.path), h),
                          "note": "要引提交请改成 %s@commit:<sha>" % os.path.basename(a.path)},
                         ensure_ascii=False))
        return 0

    bad, scanned = [], 0
    for p in a.files:
        try:
            txt = open(p, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        scanned += 1
        for pr in lint_text(txt, [p]):
            pr["file"] = p
            bad.append(pr)
    if a.json:
        print(json.dumps({"files": scanned, "problems": bad, "n": len(bad)}, ensure_ascii=False))
    else:
        print("扫描 %d 个文件 ｜ 未声明类型且不可判的 rev 引用：%d" % (scanned, len(bad)))
        for pr in bad[:20]:
            print("  ✗ %s  %s\n     ← %s" % (pr["file"], pr["token"], pr["context"]))
    return 0 if scanned and not bad else (3 if bad else 4)


if __name__ == "__main__":
    sys.exit(main())
