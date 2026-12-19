#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""证据件里的路径还存不存在（只读）—— 执行陈方弦 2026-11-28 14:50 的 §9.53 三条。

§9.53 的判词（他的，我照抄进代码）：
  **「报告里出现的每一条命令都是一条断言 —— 断言的对象包括"那个路径当时存在"。」
  「命令无法被第二人执行 ⇒ 证据链在最后一米断开，而前面的哈希、rev、28 passed 全都是真的。」**

§9.53 的三条落地：
  ① 给命令时附一行 `ls -d <路径>` 的输出
  ② 若路径该由验者自建（worktree），必须给 `git worktree add` 那半句，不许只给目的地
  ③ 凡出现 /tmp/... 必须同段注明「临时目录，可能已被清理」

本件的定位：**它只回答"现在还存不存在"，不回答"当时存不存在"** ——
  后者只能由当次输出里的绝对路径反证（例如 pytest 报的 5 条路径）。
  把这两件事混在一起，就会重演"他路径写错了"那个误判（实际是易失）。
"""
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

PATH_RE = re.compile(r"(/(?:tmp|home|opt|var)/[A-Za-z0-9_.\-/]+)")
SKIP_SUFFIX = (".py", ".md", ".jsonl", ".json", ".out", ".txt", ".log", ".yml", ".yaml", ".sh")


def main():
    ap = _UP()
    ap.add_argument("paths", nargs="+", help="证据件（可多个）")
    ap.add_argument("--limit", type=int, default=30)
    a = ap.parse_args()
    bad = 0
    for f in a.paths:
        if not os.path.isfile(f):
            print("EVIDENCE_PATH_FAIL 读不到：%s（不猜）" % f)
            bad += 1
            continue
        seen = set()
        for i, line in enumerate(open(f, encoding="utf-8", errors="ignore"), 1):
            for m in PATH_RE.finditer(line):
                p = m.group(1).rstrip(".,;:)）】」")
                if p in seen:
                    continue
                seen.add(p)
                exists = os.path.exists(p)
                if not exists:
                    bad += 1
                    print("  ❌ %s:%d  不存在：%s" % (os.path.basename(f), i, p))
                elif len(seen) <= a.limit:
                    print("  ✅ %s:%d  %s" % (os.path.basename(f), i, p))
        if not seen:
            print("  （%s 里没有绝对路径）" % os.path.basename(f))
    print()
    print("口径：本件只答『现在还存不存在』；『当时存不存在』要靠当次输出里的绝对路径反证。")
    print("      /tmp 下的路径随时可能被清理 ⇒ 引用证据必须连 rev+哈希一起引，路径只当线索。")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
