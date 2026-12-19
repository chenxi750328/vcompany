#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""commit-clean-gate.py —— 「已修复」的元判据：被测文件必须已提交（工作树干净）。

由来（2026-12-04）：
  · `filtered_at` 修好了，判据转绿 —— 但改动在**工作区**（M，+6/−1），仓库版本还是坏的；
    换机器/被 checkout 就回退，**回退时不报错**。
  · 同一族：`tr2-index` 的「新字段索引 + 旧生成器」；2026-10-29 三个未跟踪文件被工作树操作带走。
  ⇒ 所以「绿」必须满足两层：①功能判据绿 ②被测文件在 HEAD 里就是绿的（`git status --porcelain` 为空）。

用法：
  python3 tools/commit-clean-gate.py --path tools/auto-president-todo.py
  python3 tools/commit-clean-gate.py --path a.py --path b.py --json
退出码：0 全部已提交（干净）｜1 有未提交改动（M/A/D/??）｜2 路径不存在或不是 git 仓库
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CODES = {"M": "已修改未提交", "A": "已暂存未提交", "D": "已删除未提交", "R": "已重命名未提交",
         "?": "未跟踪（新文件）", "C": "已复制未提交", "U": "冲突未解决"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", action="append", required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    r = subprocess.run(["git", "-C", ROOT, "rev-parse", "--is-inside-work-tree"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print("✗ 不是 git 工作树：%s" % ROOT, file=sys.stderr)
        return 2

    missing = [p for p in a.path if not os.path.exists(os.path.join(ROOT, p))]
    miss_rel = {os.path.relpath(os.path.join(ROOT, p), ROOT) for p in missing}
    rows = []
    for p in a.path:
        rel = os.path.relpath(os.path.join(ROOT, p), ROOT)
        if rel in miss_rel:
            # 2026-12-04（测试席实测）：原来这里照样走到"clean=True/已提交"分支，
            # rc=2 对、stdout 却打 ✓ —— 把输出收进日志再 grep "✓" 的人会读到假绿。
            # 异常路径不许有绿行：单独记 unjudgeable，打印 ⏭。
            rows.append({"path": rel, "clean": None, "code": "MISSING",
                         "why": "路径不存在 ⇒ 不可判（不记通过）", "raw": ""})
            continue
        st = subprocess.run(["git", "-C", ROOT, "status", "--porcelain", "--", rel],
                            capture_output=True, text=True).stdout.strip()
        if st:
            code = st[:2].strip() or "?"
            rows.append({"path": rel, "clean": False, "code": code,
                         "why": CODES.get(code[0], "未提交改动"), "raw": st})
        else:
            rows.append({"path": rel, "clean": True, "code": "", "why": "已提交（工作树干净）", "raw": ""})

    if missing:
        for m in missing:
            print("✗ 路径不存在：%s（无法判定 ⇒ 不记通过）" % m, file=sys.stderr)
    bad = [x for x in rows if x["clean"] is False]
    if a.json:
        print(json.dumps({"ok": (not bad and not missing), "rows": rows, "missing": missing},
                         ensure_ascii=False))
    else:
        for x in rows:
            mark = "  ⏭ " if x["clean"] is None else ("  ✓ " if x["clean"] else "  ✗ ")
            tail = "" if x["clean"] is not False else "（status: %s）" % x["raw"].replace("\n", " ")
            print(mark + x["path"] + "： " + x["why"] + tail)
        if bad:
            print("\n✗ %d 个被测文件未提交 ⇒ 判据绿也不算「已修复」，先提交再验收" % len(bad))
        elif not missing:
            print("\n✅ 被测文件均已提交：判据的绿可以算数")
    return 0 if (not bad and not missing) else (2 if missing else 1)


if __name__ == "__main__":
    sys.exit(main())
