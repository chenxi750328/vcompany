#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：**拆格恒等式** + **rc 取最重时被掩盖的类别必须同屏**（陈方瑟 2026-11-29T05:02）。

一阶 `legacy + ts_missing + post == 缺 sid 行总数`（总数来自**第二遍独立数**，不是三个计数器相加）
     —— 她给的实证：拆格前单格 7631 = 拆格后 7600 + 31 ⇒ **拆格没丢行、没挪行**。
     理由：「拆格时最容易发生的事就是顺手丢几十行，而丢完之后每一格都看起来正常」。
二阶 变异：`_sum3` 忘掉 post ⇒ `holds=False` + `E_SID_CLOSURE_BROKEN`（证明一阶不是恒真）
三阶 rc 汇总行：取 20 时，仍必须同屏印出 23 类（ts_missing）与 21 类（coverage）
     —— 「rc 可以被最严重的那一类占用，但被它掩盖的类别必须在同一行同屏」。
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "ledger-merge-check.py")
FIX = os.path.join(ROOT, "tools", "_fixture-closure-tmp.jsonl")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def parse(out):
    dec = json.JSONDecoder()
    for m in [x.start() for x in re.finditer(r"\n?\{\n", out)]:
        try:
            o, _ = dec.raw_decode(out[m:])
        except Exception:
            continue
        if isinstance(o, dict) and "exempt" in o:
            return o
    return {}


def run(tool):
    r = subprocess.run([sys.executable, tool, "--registry", FIX, "--all"],
                       capture_output=True, text=True, timeout=300)
    return r.returncode, parse((r.stdout or "") + (r.stderr or "")), (r.stderr or "")


ROWS = [
    # 缺 sid + 界前 ⇒ legacy
    {"id": "TSK-CLO-LEGACY", "status": "open", "updated_ts": "2026-11-01T10:00:00+08:00",
     "change_history": [{"action": "note", "ts": "2026-11-01T10:00:00+08:00"}]},
    # 缺 sid + 两个时间戳都缺 ⇒ ts_missing_unjudgeable
    {"id": "TSK-CLO-NOTS", "status": "open", "change_history": [{"action": "note"}]},
    # 缺 sid + 界后 ⇒ post_boundary_missing
    {"id": "TSK-CLO-POST", "status": "open", "updated_ts": "2026-11-29T10:00:00+08:00",
     "change_history": [{"action": "note", "ts": "2026-11-29T10:00:00+08:00"}]},
    # 有 sid ⇒ 不进任何一格（分母的对照）
    {"id": "TSK-CLO-HASSID", "status": "open", "updated_ts": "2026-11-29T11:00:00+08:00",
     "change_history": [{"action": "note", "ts": "2026-11-29T11:00:00+08:00", "by_session": "session-x"}]},
]


def main():
    with open(FIX, "w", encoding="utf-8") as f:
        for r in ROWS:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    try:
        print("一阶 拆格恒等式（独立第二遍数出来的总数）")
        rc, d, err = run(TOOL)
        cl = (d.get("exempt") or {}).get("sid_closure") or {}
        ck("三格 = legacy 1 / ts_missing 1 / post 1",
           (cl.get("legacy_ts_before_boundary"), cl.get("ts_missing_unjudgeable"),
            cl.get("post_boundary_missing")) == (1, 1, 1), cl)
        ck("independent_total == 3（有 sid 那行不进分母）", cl.get("missing_sid_total_independent") == 3,
           cl.get("missing_sid_total_independent"))
        ck("holds=True 且 sum_of_three == independent_total",
           cl.get("holds") is True and cl.get("sum_of_three") == cl.get("missing_sid_total_independent"), cl)

        print("\n三阶 rc 汇总行：被掩盖的类别必须同屏")
        ck("stderr 里出现『另有』", "另有" in err, err.strip().splitlines()[-1][:160])
        ck("同屏印出 23 类（ts_missing_unjudgeable=1）", re.search(r"23:\s*ts_missing_unjudgeable=1", err) is not None,
           [l for l in err.splitlines() if "另有" in l][:1])
        # 21 类在夹具上 pairs=0 ⇒ 它不进"另有"（因为 21 不在 _codes 里），但括号里必须写 `=0次`；
        # 断言写成"出现 21: coverage="会误红 —— 又是我今晚第三次"断言指错路"。
        ck("21 类也有交代（要么『另有 21: coverage=』，要么括号里 21(...=0次)）",
           ("21: coverage=" in err) or (re.search(r"21\(", err) is not None and "=0次" in err),
           [l for l in err.splitlines() if "另有" in l][:1])

        print("\n二阶 变异：`_sum3` 忘掉 post ⇒ holds=False + E_SID_CLOSURE_BROKEN")
        src = open(TOOL, encoding="utf-8").read()
        old = "_sum3 = legacy_ts_before + len(ts_missing_unjudgeable) + len(post_boundary_missing)"
        mutant = src.replace(old, "_sum3 = legacy_ts_before + len(ts_missing_unjudgeable)  # MUTANT：忘掉 post")
        ck("变异落在被断言的那条路上", mutant != src, "替换未生效 ⇒ 本题无效")
        mp = os.path.join(ROOT, "tools", "_mutant-closure-tmp.py")
        try:
            with open(mp, "w", encoding="utf-8") as f:
                f.write(mutant)
            rc2, d2, err2 = run(mp)
            cl2 = (d2.get("exempt") or {}).get("sid_closure") or {}
            ck("变异体 holds=False 且 delta=+1", cl2.get("holds") is False and
               (cl2.get("missing_sid_total_independent") or 0) - (cl2.get("sum_of_three") or 0) == 1, cl2)
            ck("变异体报 E_SID_CLOSURE_BROKEN（不静默）",
               any(w.get("code") == "E_SID_CLOSURE_BROKEN" for w in (d2.get("global_warnings") or [])),
               [w.get("kind") for w in (d2.get("global_warnings") or [])][:3])
            ck("变异体的汇总行也点名了 delta", "E_SID_CLOSURE_BROKEN" in err2,
               [l for l in err2.splitlines() if "另有" in l][:1])
        finally:
            if os.path.exists(mp):
                os.unlink(mp)
        print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
        return 0 if not NG else 1
    finally:
        if os.path.exists(FIX):
            os.unlink(FIX)


if __name__ == "__main__":
    sys.exit(main())
