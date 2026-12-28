#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""照着「改了哪些件」挑出**该跑的判据件**（把 191 件全量回归变成几十件）。

为什么要有这件（2026-11-29T13:5x，我自己撞上的）：
  改一个机械件（`task-sign.py` 一行）就要重跑 191 个判据件，而单件最长 300s ⇒ 人就会不跑；
  不跑的回归等于没有回归。判据：**回归入口必须接受"我只改了这几件"这个输入**，
  否则它只能被全量使用，而全量在日常改动里跑不动。

挑选规则（**下界**，不是全集）：
  ① 一跳：判据件源码里**出现**被改件的文件名 ⇒ 选中（`importlib` 按路径加载的形态也靠这条）。
  ② 两跳：被改件 → 引用它的件 → 判据件（打印链路，读者能看出为什么被选中）。
  ③ 显式补充：`--also`（如公共件 `_cli.py` 改了，但它被 90 个件引用，两跳已覆盖）。
  已知看不见：按"读了同一个台账字段/同一个数"耦合的判据件（语义耦合），**选不到** ⇒ 报出的集合是下界。
  判据：**下界必须自报是下界** —— 否则"跑绿了"会被读成"没坏别的地方"。

用法：
  python3 tools/affected-tests.py --since HEAD~1            # 改了哪些件，该跑哪些判据件（只列）
  python3 tools/affected-tests.py --since HEAD~1 --run      # 真跑，逐件给 rc，有红则 rc=3
  python3 tools/affected-tests.py --paths tools/task-sign.py
rc：0 = 无需跑或全绿；3 = 有红（发现）；2 不用（码表里 2 是"判据失效·不可判"）。
"""
import argparse
import io
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")


def _tests():
    return sorted(f for f in os.listdir(TOOLS)
                  if f.startswith("_test") and f.endswith(".py"))


def _sources():
    return sorted(f for f in os.listdir(TOOLS) if f.endswith(".py"))


def _read(name):
    try:
        return io.open(os.path.join(TOOLS, name), encoding="utf-8").read()
    except Exception:
        return ""


def changed_since(rev):
    out = subprocess.run(["git", "-C", ROOT, "diff", "--name-only", rev, "HEAD"],
                         capture_output=True, text=True).stdout
    return [l.strip() for l in out.splitlines() if l.strip()]


def select(changed, also=()):
    """返回 (selected: {test: chain}, changed_tool_basenames)"""
    names = set()
    for p in list(changed) + list(also):
        b = os.path.basename(p)
        if b.endswith(".py"):
            names.add(b)
    tests = _tests()
    tsrc = {t: _read(t) for t in tests}
    src = {s: _read(s) for s in _sources() if not s.startswith("_test")}

    # ① 一跳
    sel, chain = {}, {}
    for t in tests:
        hit = sorted(n for n in names if n in tsrc[t])
        if hit:
            sel[t] = 1
            chain[t] = ["直接出现: " + ", ".join(hit)]
    # ② 两跳（被改件 → 引用它的件 → 判据件）
    mid = {}
    for s, body in src.items():
        if s in names:
            continue
        hits = sorted(n for n in names if n in body)
        if hits:
            mid[s] = hits
    for t, body in tsrc.items():
        if t in sel:
            continue
        via = sorted(s for s in mid if s in body)
        if via:
            sel[t] = 2
            chain[t] = ["经 %s（它引用了 %s）" % (", ".join(via), ", ".join(sorted({h for v in via for h in mid[v]})))]
    return sel, chain, sorted(names)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--since", default="HEAD~1")
    ap.add_argument("--paths", default="")
    ap.add_argument("--also", action="append", default=[])
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    changed = [p.strip() for p in a.paths.split(",") if p.strip()] or changed_since(a.since)
    tool_changed = [p for p in changed if p.startswith("tools/") and p.endswith(".py")]
    if not tool_changed:
        payload = {"rc": 0, "changed_n": len(changed), "tool_changed_n": 0,
                   "selected_n": 0, "selected": [], "run": None,
                   "note": "本次改动没有 tools/*.py ⇒ 不选判据件（本件只管机械件）"}
        print(json.dumps(payload, ensure_ascii=False, indent=1) if a.json else
              "本次改动没有 tools/*.py ⇒ 无需选（0 件判据件）")
        return 0

    sel, chain, names = select(changed, a.also)
    runs = None
    if a.run:
        runs = []
        for t in sorted(sel):
            p = subprocess.run([sys.executable, os.path.join(TOOLS, t)],
                               capture_output=True, text=True, cwd=ROOT, timeout=600)
            tail = [l for l in (p.stdout or "").splitlines() if ("PASS=" in l or "判定" in l or "❌" in l)]
            runs.append({"test": t, "rc": p.returncode, "tail": tail[-2:] if tail else (p.stdout or p.stderr or "")[-160:]})
    red = [r for r in (runs or []) if r["rc"] != 0]
    payload = {"rc": 3 if red else 0,
               "changed_n": len(changed), "tool_changed_n": len(tool_changed),
               "tool_changed": names,
               "selected_n": len(sel),
               "selected": [{"test": t, "hops": sel[t], "why": chain[t]} for t in sorted(sel)],
               "run": runs,
               "red_n": len(red),
               "bound_note": "**下界**：只按『文件名出现』选（一跳 + 两跳）⇒ 按语义耦合的判据件选不到；"
                             "跑绿只证明这些件没红，不证明别处没坏。"}
    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print("改动 tools/*.py %d 个：%s" % (len(tool_changed), ", ".join(names)))
        print("选中判据件 %d 个（下界；语义耦合的选不到）" % len(sel))
        for t in sorted(sel):
            print("  %s  [%d 跳]  %s" % (t, sel[t], chain[t][0]))
        if runs:
            print("—— 真跑：")
            for r in runs:
                print("  %s rc=%d %s" % (r["test"], r["rc"], "" if r["rc"] == 0 else " ← ❌"))
        if red:
            print("红 %d 个 ⇒ rc=3" % len(red))
    return 3 if red else 0


if __name__ == "__main__":
    sys.exit(main())
