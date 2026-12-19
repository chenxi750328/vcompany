#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""四件快照闸门的活负控（VP 2026-11-30T13:56 三的验收判据）

一阶 正控：快照新鲜 ⇒ 四件都**不**报 snapshot_stale（证明这判据不是全盘红 ⇒ 不会第一天被关掉）
二阶 负控：把 doc_blob 改坏（=真源改了没重建）⇒ 四件都 rc=22 且印 snapshot_stale
三阶 承重：把 task-update 的闸门调用删掉 ⇒ 二阶里它的红**必须消失**
        （若仍红，说明二阶红不是由这条判据产生的，那"加判据"就是无效动作）
"""

# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP = os.path.join(ROOT, "config/flow/templates.json")
CASES = {
    "task-register": ["python3", "tools/task-register.py", "--dry-run", "--json", '{"title":"gate-probe"}'],
    "task-update": ["python3", "tools/task-update.py", "--id", "TSK-DEL-0819", "--substage", "PROPOSE"],
    "flow-instance": ["python3", "tools/flow-instance.py", "create", "--template", "WO-FIX", "--title", "probe"],
    "flow-backfill": ["python3", "tools/flow-backfill.py"],
}


def run(cmd):
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def stale_snapshot():
    d = json.load(open(SNAP, encoding="utf-8"))
    d["meta"]["doc_blob"] = "deadbeef"
    json.dump(d, open(SNAP, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def main():
    bak = SNAP + ".testbak"
    shutil.copy2(SNAP, bak)
    bad = 0
    try:
        print("— 一阶 正控（快照新鲜）：四件都不得报 snapshot_stale")
        for name, cmd in CASES.items():
            rc, out = run(cmd)
            hit = "snapshot_stale" in out
            print("  [%s] %-14s rc=%-3d snapshot_stale=%s" % ("PASS" if not hit else "FAIL", name, rc, hit))
            bad += 1 if hit else 0

        print("— 二阶 负控（doc_blob 改坏）：四件都必须 rc=22 + snapshot_stale")
        stale_snapshot()
        for name, cmd in CASES.items():
            rc, out = run(cmd)
            ok = (rc == 22 and "snapshot_stale" in out)
            print("  [%s] %-14s rc=%-3d snapshot_stale=%s" % ("PASS" if ok else "FAIL", name, rc,
                                                             "snapshot_stale" in out))
            bad += 1 if not ok else 0

        print("— 三阶 承重（删掉 task-update 的闸门调用）：它的红必须消失")
        src_p = os.path.join(ROOT, "tools/task-update.py")
        src = open(src_p, encoding="utf-8").read()
        anchor = "            _ok, _msg = _rf()"
        assert anchor in src, "锚点不在 ⇒ 三阶无效，别报通过"
        open(src_p, "w", encoding="utf-8").write(src.replace(anchor, "            _ok, _msg = (True, '')"))
        try:
            rc, out = run(CASES["task-update"])
            gone = "snapshot_stale" not in out
            print("  [%s] task-update 闸门删掉后 rc=%-3d snapshot_stale=%s（应消失）"
                  % ("PASS" if gone else "FAIL", rc, "snapshot_stale" in out))
            bad += 1 if not gone else 0
        finally:
            open(src_p, "w", encoding="utf-8").write(src)
    finally:
        shutil.copy2(bak, SNAP)
        os.remove(bak)
    print("三格：域=四件快照闸门｜坏项=%d｜通过=%s" % (bad, "YES" if bad == 0 else "NO"))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
