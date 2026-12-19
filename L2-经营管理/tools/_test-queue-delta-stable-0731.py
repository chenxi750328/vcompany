#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0731 AC5-a 的测量尺必须自带基线稳定性（陈正齐 2026-11-29T15:38）

他说的问题：`B=$(grep -c ...)` 前后取差值，**基线那一刻文件若在变**，别处并发写进来的行
会被算进「新增」—— 于是读出的 0 与否都不可信。**0 尤其危险：它是 AC5-a 的"绿"。**

本条钉四件事：
  ① 稳定窗口 ⇒ 数得对（新增行按 by 过滤）
  ② 期间被**追加**（合法并发）⇒ 仍能判，但新增必须数进去（不许漏）
  ③ 基线被**改写/截断**（前缀对不上/文件变短）⇒ rc=4 **不可判**，绝不返回 0
  ④ 期间有**不可解析行** ⇒ rc=4（不可解析的行可能正是该 caller 的，报 0 就是替它开脱）
三阶：变异把「前缀对齐」删掉 ⇒ ③-1 必红（证明这条判据不是靠巧合绿）。

末行：判据：✅N ❌M
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "queue-delta-stable.py")
PY = sys.executable
OK = FAIL = 0


def ck(name, cond, detail=None):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ " + name)
    else:
        FAIL += 1
        print("  ❌ " + name + ("  ← " + str(detail) if detail is not None else ""))


def run(*args):
    r = subprocess.run([PY, TOOL] + list(args), capture_output=True, text=True, timeout=300)
    try:
        return r.returncode, json.loads(r.stdout or "{}"), r
    except Exception:
        return r.returncode, {}, r


def line(by, tid, ts="2026-11-29T00:00:00+08:00"):
    return json.dumps({"by": by, "id": tid, "ts": ts, "status": "queued"}, ensure_ascii=False) + "\n"


def main():
    tmp = tempfile.mkdtemp(prefix="qds-")
    try:
        q = os.path.join(tmp, "q.jsonl")
        base = os.path.join(tmp, "base.json")
        with open(q, "w", encoding="utf-8") as f:
            f.write(line("chenzhengqi", "R-1"))
            f.write(line("chenzhengqi", "R-2"))
            f.write(line("chenfangxian", "R-3"))

        print("\n[① 稳定窗口：数得对，且按 by 过滤]")
        rc0, d0, _ = run("--file", q, "--capture", "--out", base, "--json")
        ck("①-1 基线落盘 rc=0", rc0 == 0 and d0.get("rc") == 0, (rc0, d0.get("rc")))
        rc1, d1, _ = run("--file", q, "--measure", "--baseline", base, "--by", "chenzhengqi", "--json")
        ck("①-2 没有新增 ⇒ new_by_caller=0 且 rc=0", d1.get("new_by_caller") == 0 and rc1 == 0, (rc1, d1))
        ck("①-3 输出带基线与当前的 (行数/sha256)，读者能判是不是同一条基线",
           (d1.get("base") or {}).get("sha256") and (d1.get("cur") or {}).get("sha256"), d1)

        print("\n[② 期间被追加（合法并发）⇒ 新增必须被数进去，不许漏]")
        with open(q, "a", encoding="utf-8") as f:
            f.write(line("chenzhengqi", "R-4"))
            f.write(line("chenfangxian", "R-5"))
        rc2, d2, _ = run("--file", q, "--measure", "--baseline", base, "--by", "chenzhengqi", "--json")
        ck("②-1 该 caller 新增=1（R-4），不被别席的行冲掉", d2.get("new_by_caller") == 1, d2.get("new_by_caller"))
        ck("②-2 窗口内总新增=2", d2.get("new_total") == 2, d2.get("new_total"))
        ck("②-3 有新增 ⇒ rc=3（FINDINGS，不是绿）", rc2 == 3, rc2)

        print("\n[③ 基线被改写/截断 ⇒ rc=4 不可判，绝不返回 0]")
        shutil.copy(q, os.path.join(tmp, "q.bak"))
        with open(q, "w", encoding="utf-8") as f:      # 截断：只剩 1 行
            f.write(line("chenzhengqi", "R-1"))
        rc3, d3, r3 = run("--file", q, "--measure", "--baseline", base, "--json")
        ck("③-1 文件变短 ⇒ rc=4", rc3 == 4, rc3)
        ck("③-2 明白报 E_BASELINE_REWRITTEN（不是含糊的『有变化』）",
           "E_BASELINE_REWRITTEN" in json.dumps(d3, ensure_ascii=False), d3.get("problems"))

        shutil.copy(os.path.join(tmp, "q.bak"), q)
        _rows = open(q, encoding="utf-8").read().splitlines(True)
        _rows[0] = line("chenzhengqi", "R-1-MUTATED")     # 既有行被改写（行数不变）
        open(q, "w", encoding="utf-8").writelines(_rows)
        rc3b, d3b, _ = run("--file", q, "--measure", "--baseline", base, "--json")
        ck("③-3 既有行被改写（行数不变、只是内容变）⇒ 仍 rc=4（前缀对齐才是『同一条基线』）",
           rc3b == 4, (rc3b, d3b.get("problems")))

        print("\n[④ 期间有不可解析行 ⇒ rc=4（不可解析的行可能正是该 caller 的）]")
        shutil.copy(os.path.join(tmp, "q.bak"), q)
        with open(q, "a", encoding="utf-8") as f:
            f.write("{这不是合法 JSON\n")
        rc4, d4, _ = run("--file", q, "--measure", "--baseline", base, "--by", "chenzhengqi", "--json")
        ck("④-1 rc=4", rc4 == 4, rc4)
        ck("④-2 报 E_UNPARSEABLE", "E_UNPARSEABLE" in json.dumps(d4, ensure_ascii=False), d4.get("problems"))

        print("\n[⑤ 三阶：删掉前缀对齐 ⇒ ③-1/③-3 必红（证明这条判据不是靠巧合绿）]")
        src = open(TOOL, encoding="utf-8").read()
        mark = "        if curh[:len(pre)] != pre:"
        ck("⑤-0 变异点存在（不是空变异）", mark in src, "")
        mut = os.path.join(tmp, "mut-qds.py")
        open(mut, "w", encoding="utf-8").write(src.replace(mark, "        if False:", 1))
        shutil.copy(os.path.join(tmp, "q.bak"), q)
        shutil.copy(os.path.join(tmp, "q.bak"), os.path.join(tmp, "q2.jsonl"))
        q2 = os.path.join(tmp, "q2.jsonl")
        base2 = os.path.join(tmp, "base2.json")
        subprocess.run([PY, mut, "--file", q2, "--capture", "--out", base2, "--json"],
                       capture_output=True, text=True, timeout=300)
        _rows = open(q2, encoding="utf-8").read().splitlines(True)
        _rows[0] = line("chenzhengqi", "R-1-MUTATED")
        open(q2, "w", encoding="utf-8").writelines(_rows)
        rm = subprocess.run([PY, mut, "--file", q2, "--measure", "--baseline", base2, "--json"],
                            capture_output=True, text=True, timeout=300)
        try:
            dm = json.loads(rm.stdout or "{}")
        except Exception:
            dm = {}
        ck("⑤-1 变异体：既有行被改写却报『可判』⇒ ③-1/③-3 会红（说明前缀对齐真的是那条判据的牙）",
           rm.returncode != 4, (rm.returncode, dm.get("status")))

        print("\n[⑥ 用法拒：capture/measure 二选一、measure 必须有 baseline]")
        rc6, _, r6 = run("--file", q)
        ck("⑥-1 两个都没给 ⇒ rc=20", rc6 == 20, rc6)
        rc7, _, r7 = run("--file", q, "--measure", "--json")
        ck("⑥-2 measure 无 baseline ⇒ rc=20", rc7 == 20, rc7)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL, "subject": TOOL},
                     ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
