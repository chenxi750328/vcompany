#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""repo-grep-closed.py —— 把"全仓只有 N 处"从结论变成 closed_list

★ VP 2026-11-30T14:53 三：
  我说「4da667e9 全仓只出现在我自己的聊天文本里」。他核出 **3 处**（我只提了 1 处），
  实质结论成立，**但形式缺一格**：
  ⇒ **"全仓"必须写成 closed_list**（查了哪些后缀、哪些目录、命中几处、逐处定性）。
     否则「全仓只有我的聊天」这句话**自己就是一个未枚举全的"没有"** ——
     恰好是我们今天判了十几次的错，只不过这次落在**诚实的一方**身上。
  ⇒ 一句话：**诚实的结论也需要 closed_list，否则它无法与"我没查"区分。**

用法：
  python3 tools/repo-grep-closed.py --needle 4da667e9
输出：①枚举范围（后缀 closed_list + 目录）②命中处 file:line 逐处 ③逐处定性 ④三格
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# ★ 后缀是 **closed_list**（写在代码里，不靠"我记得查过哪些"）
SUFFIXES = (".md", ".json", ".jsonl", ".py", ".yaml", ".yml", ".txt", ".sh")
# ★ 目录也是 closed_list；跳过 .git 与二进制目录，跳过的**必须印出来**
SKIP_DIRS = (".git", "node_modules", "__pycache__", "reports/snapshots")


def classify(path, line):
    """逐处定性：是"证据件"还是"某人自己的文本"。定性规则也是 closed_list。"""
    p = path.replace(os.sep, "/")
    if "/chats.jsonl" in p:
        return "own_text:chat"
    if "/memory/" in p:
        return "own_text:memory"
    if "post-check-audit" in p or "/audit-" in p:
        return "archived_quote:audit（归档了某人的原话）"
    if p.startswith("reports/evidence/") or "/evidence/" in p:
        return "evidence"
    return "other"


def scan(needle):
    hits = []
    for dp, dns, fns in os.walk(ROOT):
        rel_dp = os.path.relpath(dp, ROOT).replace(os.sep, "/")
        if any(rel_dp == s or rel_dp.startswith(s + "/") for s in SKIP_DIRS):
            dns[:] = []
            continue
        for fn in fns:
            if not fn.endswith(SUFFIXES):
                continue
            p = os.path.join(dp, fn)
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    for i, line in enumerate(f, 1):
                        if needle in line:
                            hits.append((os.path.relpath(p, ROOT), i, line.strip()[:120]))
            except OSError:
                continue
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--needle", required=True)
    a = ap.parse_args()
    print("域=%s｜时刻=%s" % (ROOT, __import__("datetime").datetime.now().astimezone()
                              .strftime("%Y-%m-%dT%H:%M:%S%z")))
    print("closed_list(后缀) = %s" % (list(SUFFIXES),))
    print("closed_list(跳过目录) = %s" % (list(SKIP_DIRS),))
    hits = scan(a.needle)
    print("命中 %d 处：" % len(hits))
    kinds = {}
    for p, ln, txt in hits:
        k = classify(p, txt)
        kinds[k] = kinds.get(k, 0) + 1
        print("  · %s:%d  [%s]  %s" % (p, ln, k, txt))
    print("逐处定性汇总 = %s" % kinds)
    ev = sum(v for k, v in kinds.items() if k.startswith("evidence"))
    print("三格（域=上述 closed_list｜单位=命中处数）：坏项=%d（其中独立证据件 %d）｜通过=%s"
          % (len(hits), ev, "NO" if ev else "YES（注：无独立证据件 ≠ 事件没发生，只说明只有当事人文本）"))
    return 0 if not ev else 3


if __name__ == "__main__":
    sys.exit(main())
