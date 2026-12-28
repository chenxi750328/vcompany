#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-ledger-torn.py — 判据：台账撕裂必须红，且不许拿旧值顶上（评审 R7①）

要证的命题：
  ① 干净台账 ⇒ 正常算出 next（rc=0），并真派出单；
  ② 末行被截断（写者写到一半）⇒ `E_LEDGER_TORN`，`--next` rc=6、桥 rc=6，**队列一个字不长**；
  ③ 中间有不可解析行（末行完整）⇒ 同样 `E_LEDGER_TORN`；
  ④ 负控：用 WF_LEDGER_TORN_OFF=1 关掉检测 ⇒ ② 必须变回 rc=0（证明判据测的是检测本身）。

只读：台账/队列/流程定义全在 /tmp 副本。
用法：python3 tools/_test-ledger-torn.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
FAILS, CELLS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


class Box:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="torn-")
        self.reg = os.path.join(self.dir, "reg.jsonl")
        self.queue = os.path.join(self.dir, "queue.jsonl")
        self.wfdir = os.path.join(self.dir, "wf")
        os.makedirs(self.wfdir)
        json.dump({"flow_id": "WF-T7", "title": "判据", "owner": {"ag": "chenzhengqi"},
                   "nodes": [{"id": "N1", "stage": "设计", "task_ref": "TSK-A",
                              "on_pass": {"to": "DONE"}, "on_fail": []}]},
                  open(os.path.join(self.wfdir, "WF-T7.flow.json"), "w", encoding="utf-8"),
                  ensure_ascii=False)
        self.set_clean()

    def set_clean(self):
        with open(self.reg, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "TSK-A", "status": "open"}) + "\n")

    def set_torn_tail(self):
        self.set_clean()
        with open(self.reg, "a", encoding="utf-8") as f:
            f.write('{"id": "TSK-A", "status": "clo')

    def set_bad_middle(self):
        with open(self.reg, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "TSK-A", "status": "open"}) + "\n")
            f.write("{这不是 JSON\n")
            f.write(json.dumps({"id": "TSK-B", "status": "open"}) + "\n")

    def env(self, off=False):
        e = dict(os.environ, TASK_REGISTRY=self.reg, WF_DEF_DIR=self.wfdir,
                 DISPATCH_QUEUE=self.queue, DISPATCH_RUNS=os.path.join(self.dir, "runs.jsonl"),
                 WF_DISPATCH_EVENTS=os.path.join(self.dir, "ev.jsonl"))
        e.pop("WF_LEDGER_TORN_OFF", None)
        if off:
            e["WF_LEDGER_TORN_OFF"] = "1"
        return e

    def run(self, args, off=False):
        p = subprocess.run([PY] + args, capture_output=True, text=True, env=self.env(off), cwd=ROOT)
        return p.returncode, (p.stdout or "") + (p.stderr or "")

    def qlen(self):
        return sum(1 for l in open(self.queue, encoding="utf-8") if l.strip()) if os.path.exists(self.queue) else 0

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def main():
    print("=" * 72)
    print("判据：台账撕裂 ⇒ fail-closed（不拿旧值顶上）")
    print("=" * 72)
    wi = os.path.join(ROOT, "tools/workflow-instance.py")
    wd = os.path.join(ROOT, "tools/wf-dispatch.py")

    b = Box()
    rc, out = b.run([wi, "--flow", "WF-T7", "--next"])
    cell("① 干净台账 ⇒ 正常算出 next（rc=0）", rc == 0 and "N1" in out, "rc=%d" % rc)

    # 干净台账下桥要真的能派（证明 ② 的「不派」不是因为它本来就不派）
    rc_p, out_p = b.run([wd, "--flow", "WF-T7", "--dry-run"])
    cell("①b 干净台账 ⇒ 桥可派（dry-run 报 DRY_RUN/DISPATCHED，不是拒派）",
         rc_p == 0 and ("DRY_RUN" in out_p or "DISPATCHED" in out_p),
         "rc=%d" % rc_p)

    b.set_torn_tail()
    rc2, out2 = b.run([wi, "--flow", "WF-T7", "--next"])
    cell("② 末行截断 ⇒ --next rc=6 且报 E_LEDGER_TORN",
         rc2 == 6 and "E_LEDGER_TORN" in out2, "rc=%d" % rc2)

    n0 = b.qlen()
    rc3, out3 = b.run([wd, "--flow", "WF-T7"])
    cell("②b 末行截断 ⇒ 桥 rc=6、**队列不长**（不派单、不拿旧值顶上）",
         rc3 == 6 and "E_LEDGER_TORN" in out3 and b.qlen() == n0,
         "rc=%d 队列 %d→%d" % (rc3, n0, b.qlen()))

    b.set_bad_middle()
    rc4, out4 = b.run([wi, "--flow", "WF-T7", "--next"])
    cell("③ 中间不可解析行 ⇒ 同样 E_LEDGER_TORN（rc=6）",
         rc4 == 6 and "E_LEDGER_TORN" in out4, "rc=%d" % rc4)

    b.set_torn_tail()
    rc5, out5 = b.run([wi, "--flow", "WF-T7", "--next"], off=True)
    cell("④ 负控：关掉撕裂检测 ⇒ ② 变回 rc=0（判据测的是检测本身）", rc5 == 0, "rc=%d" % rc5)
    b.close()

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
