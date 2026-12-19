#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-wf-terminate.py — 判据：残留实例可被列出并停掉（块 C②）

要证的命题：
  ① `wf.py list --json` 能列出实例与状态（真源 = Temporal，不是本地自报）；
  ② `wf.py list --stale --older-than 0 --json` 能把"起了就没动静"的实例挑出来；
  ③ `wf.py terminate --id … --reason …` ⇒ 实例进入 TERMINATED（且理由落档）；
  ④ 负控：同批另一个不 terminate 的实例**仍是 RUNNING**（证明 ③ 真在起作用，不是"起完就自动死"）。

做法：起两个 Step0Flow 实例但**不起 worker**（任务永远挂起 ⇒ RUNNING），不碰生产实例。
用法：python3 tools/_test-wf-terminate.py（需 venv python 或依赖自举）
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF = os.path.join(ROOT, "tools/wf.py")
PY = sys.executable
FAILS, CELLS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


def wf(args):
    p = subprocess.run([PY, WF] + args, capture_output=True, text=True, cwd=ROOT, timeout=180)
    txt = (p.stdout or "") + (p.stderr or "")
    data = None
    for line in (p.stdout or "").splitlines():
        if line.strip().startswith("{"):
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                pass
    return p.returncode, txt, data


def status_of(wid):
    """状态一律问引擎列表（describe 口径）；query 在无 worker 时会超时，不能当状态源。"""
    rc, txt, d = wf(["list", "--json"])
    for r in (d or {}).get("workflows") or []:
        if r.get("id") == "wf-" + wid:
            return r.get("status")
    return None


def main():
    print("=" * 72)
    print("判据：残留实例可列出、可停（terminate）")
    print("=" * 72)
    tmp = tempfile.mkdtemp(prefix="term-")
    os.makedirs(os.path.join(tmp, "briefs"), exist_ok=True)
    # 传"实例 id"（wf.py 自己加 wf- 前缀），不要重复带前缀（否则变成 wf-wf-xxx）
    ids = ["judgeC-%d-a" % os.getpid(), "judgeC-%d-b" % os.getpid()]
    started = []
    try:
        for i in ids:
            rc, txt, _ = wf(["start", "--id", i, "--flow-def", "data/workflow/e2e-smoke.flow.json",
                             "--run-dir", os.path.join(tmp, "run-" + i[-1]),
                             "--brief-dir", os.path.join(tmp, "briefs")])
            if rc == 0:
                started.append(i)

        # ① list 能看到
        rc1, txt1, d1 = wf(["list", "--json"])
        rows = (d1 or {}).get("workflows") or []
        got = {r.get("id"): r.get("status") for r in rows}
        want = ["wf-" + i for i in started]
        cell("① list --json 列出实例与状态（真源=Temporal）",
             rc1 == 0 and all(i in got for i in want),
             "起=%d 列出=%d 状态=%s" % (len(started), len(rows),
                                    [got.get(i) for i in want]))

        # ② stale 能挑出来（older-than 0 ⇒ 全部算"老旧"）
        rc2, txt2, d2 = wf(["list", "--stale", "--older-than", "0", "--json"])
        stale = (d2 or {}).get("workflows") or []
        cell("② list --stale --older-than 0 能挑出挂着的实例",
             rc2 == 0 and all(any(s.get("id") == i for s in stale) for i in want),
             "stale=%d" % len(stale))

        # ③ terminate a
        rc3, txt3, _ = wf(["terminate", "--id", ids[0], "--reason", "判据清理"])
        st_a = status_of(ids[0])
        cell("③ terminate 后状态 = TERMINATED",
             rc3 == 0 and st_a == "TERMINATED", "rc=%d status=%s" % (rc3, st_a))

        # ④ 负控：b 没 terminate ⇒ 仍 RUNNING
        st_b = status_of(ids[1])
        cell("④ 负控：未 terminate 的实例仍 RUNNING（证明 ③ 真起作用）",
             st_b == "RUNNING", "status=%s" % st_b)
    finally:
        for i in started:
            wf(["terminate", "--id", i, "--reason", "判据收尾清理"])
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
