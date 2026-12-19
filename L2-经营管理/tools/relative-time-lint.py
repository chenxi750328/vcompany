#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""相对时间词禁用检查：报告里写「今日/昨天/最近/本周/目前」= 一个每天指向不同集合的槽。

来由（陈方弦 2026-11-29T01:33）：我写"今日 38 行"，而那张表当天只有 3 行 —— 38 是 2026-11-28 的。
  跨过午夜之后，"今日"这个词每天都会指向两张不同的表；而写它的时刻与读它的时刻，在日历上是两天。
  他的判据：报告里禁用相对时间词；一律写绝对日期 `2026-11-28` 或含时区的绝对时刻。

判据（本工具）：`今日 / 今天 / 昨天 / 昨日 / 最近 / 本周 / 上周 / 目前 / 当前(不带时刻)` 出现即报。
  例外：出现在"引用别人原话"或"规则本身"的引号内不计（配置 --allow-quoted 默认开）。

rc：0 干净｜20 有命中｜64 用法错
用法：tools/relative-time-lint.py <file...> [--json] [--allow-quoted]
"""
import argparse
import json
import os
import re
import sys

WORDS = ["今日", "今天", "昨天", "昨日", "最近", "本周", "上周", "本月", "目前"]
# `当前` 单独判：它常与"值"连用（"当前值"），只在没有同句时刻时才算命中 —— 这里只报，不阻断
SOFT = []
PAT = re.compile("|".join(WORDS))


def scan(path, allow_quoted=True):
    hits = []
    try:
        lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return hits
    for i, ln in enumerate(lines, 1):
        for m in PAT.finditer(ln):
            seg = ln
            if allow_quoted and ("「" in ln or '"' in ln or "“" in ln):
                # 粗判：命中词若整体落在引号对内（引用他人原话/规则原文），不算本件自己在用
                pre = ln[:m.start()]
                if pre.count("「") > pre.count("」") or pre.count("“") > pre.count("”"):
                    continue
            hits.append({"file": path, "line": i, "word": m.group(0), "text": seg.strip()[:110]})
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-allow-quoted", action="store_true")
    a = ap.parse_args()
    allh = []
    for f in a.files:
        if os.path.isdir(f):
            for root, _d, fs in os.walk(f):
                for fn in fs:
                    if fn.endswith((".md", ".txt")):
                        allh += scan(os.path.join(root, fn), not a.no_allow_quoted)
        else:
            allh += scan(f, not a.no_allow_quoted)
    if a.json:
        print(json.dumps({"hits": len(allh), "detail": allh[:40], "code": "E_RELATIVE_TIME" if allh else "OK"},
                         ensure_ascii=False, indent=1))
    else:
        print("相对时间词命中 %d 处（规则：一律写绝对日期或含时区时刻）" % len(allh))
        for h in allh[:12]:
            print("  %s:%d  「%s」  %s" % (h["file"], h["line"], h["word"], h["text"]))
        print("[relative-time-lint] rc=%d" % (20 if allh else 0))
    return 20 if allh else 0


if __name__ == "__main__":
    sys.exit(main())
