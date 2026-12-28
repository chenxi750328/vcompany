#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""⚠️ 本件是**线索仪，不是门禁**（CTO 2026-12-04 20:3x 降级）。

为什么降级：它量的是「if 旁边有没有写 `# 阶N` 注释」，而注释可以补、执行不能假。
测试席同日对照实验：同一批 3 件，本件报 38 条未配，coverage --branch 实测只有 **3 条真缺**。
⇒ **门禁只认 tools/judge-branch-executed.py**（决定结论分支必须被 --selftest 实际执行）。
本件保留用途：快速找出"哪些分支是决定结论的"，给执行仪当输入。

判据件的分支覆盖：每个能改变结论的 `if` 必须有归属。

口径（CTO 2026-12-04 19:1x 裁定，回应测试席 ❸）：
  · 「判据件自身的 if 分支」是最难机检的一档，但不是不能机检 —— 只要要求每个 `if`
    在同一行或紧邻上一行带标记：
         # 阶N      ⇒ 该分支由第 N 阶自证覆盖
         # no-verdict ⇒ 该分支不改变结论（纯 IO/解析兜底）
  · 没标记的 if 视作「没验过的分支」⇒ 报出来。
  · 反过来也不轻信：`# no-verdict` 的数量本身要打印（防止把难验的分支全标成 no-verdict）。

用法：python3 tools/judge-branch-coverage.py <件> [<件>...] [--json]
rc：0 全部配齐 ｜ 1 有未配分支 ｜ 2 不可判（文件不存在/无 if）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

STAGE = re.compile(r"#\s*阶\s*(\d+)")
NOVERD = re.compile(r"#\s*no-verdict")
IF = re.compile(r"^(\s*)if\s")

# ★ 2026-12-04 20:3x（CTO，采纳测试席 chat-20261204-202724 那一刀）：
#   原来把"未配阶的 if"一律当欠账，导致"要不要开硬门禁"这件事无法定论。
#   真正的分界是：**这个分支能不能改变结论**。
#     决定结论：分支体里出现 `return <int>` / `rc = <int>` / `<list>.append(`（往"决定 rc 的那个列表"里加）
#     纯兜底：if not s: continue / isinstance 校验 / 解析失败跳过 —— 不改变结论
#   ★ 最容易漏的是 append：它不直接写 rc，而是往决定 rc 的列表里加东西。只找 return 会漏一半。
VERDICT_RET = re.compile(r"\breturn\s+(-?\d+|True|False)\b")
VERDICT_RC = re.compile(r"\brc\s*=\s*\d")
VERDICT_APP = re.compile(r"\.(append)\(|\bproblems\b|\.extend\(")


def _block(lines, i):
    """取 if 的分支体（按缩进）：直到出现缩进不深于 if 的行。"""
    ind = len(lines[i]) - len(lines[i].lstrip())
    body = []
    for j in range(i + 1, min(len(lines), i + 40)):
        ln = lines[j]
        if not ln.strip():
            body.append(ln)
            continue
        cur = len(ln) - len(ln.lstrip())
        if cur <= ind:
            break
        body.append(ln)
    return body


def is_verdict(lines, i):
    body = _block(lines, i)
    txt = "\n".join(body)
    # else 分支也可能决定结论（如 "否则判绿"）
    return bool(VERDICT_RET.search(txt) or VERDICT_RC.search(txt) or VERDICT_APP.search(txt))


def scan(path):
    if not os.path.isfile(path):
        return None
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    total = staged = noverd = 0
    v_total = v_staged = v_unmarked = 0
    unmarked_fallback = 0
    unmarked = []
    for i, ln in enumerate(lines):
        if not IF.match(ln):
            continue
        total += 1
        here = ln + (lines[i + 1] if i + 1 < len(lines) else "")
        prev = lines[i - 1] if i > 0 else ""
        _v = is_verdict(lines, i)
        if _v:
            v_total += 1
        if STAGE.search(here) or STAGE.search(prev):
            if _v:
                v_staged += 1
            staged += 1
        elif NOVERD.search(here) or NOVERD.search(prev):
            noverd += 1
        else:
            if _v:
                v_unmarked += 1
                unmarked.append((i + 1, ln.strip()[:90]))
            else:
                unmarked_fallback += 1
    return {"file": path, "if_total": total, "staged": staged,
            "no_verdict": noverd, "unmarked": unmarked,
            "verdict_if": v_total, "verdict_staged": v_staged,
            "verdict_unmarked": v_unmarked, "fallback_unmarked": unmarked_fallback}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rows, worst = [], 0
    for f in a.files:
        r = scan(f)
        if r is None:
            print("⏭️ 不可判：%s 不存在" % f)
            worst = max(worst, 2)
            continue
        rows.append(r)
        worst = max(worst, 1 if r["unmarked"] else worst)
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return worst
    bad = sum(r["verdict_unmarked"] for r in rows)
    print("【三格】域 = %d 件 ｜ **决定结论的分支未配阶 = %d** ｜ 已配齐的件 = %d"
          % (len(rows), bad, sum(1 for r in rows if not r["verdict_unmarked"])))
    for r in rows:
        print("  %s ｜if %d ｜**决定结论 %d**（配阶 %d / 未配 %d）｜纯兜底未配 %d ｜no-verdict %d"
              % (os.path.basename(r["file"]), r["if_total"], r["verdict_if"],
                 r["verdict_staged"], r["verdict_unmarked"],
                 r["fallback_unmarked"], r["no_verdict"]))
        for ln, txt in r["unmarked"][:3]:
            print("      L%-5d %s" % (ln, txt))
    print("结论：未配 %d 条 ⇒ rc=%d" % (bad, worst))
    return worst


if __name__ == "__main__":
    sys.exit(main())
