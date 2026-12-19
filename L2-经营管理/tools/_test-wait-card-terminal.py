#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-wait-card-terminal.py — 判据：引擎「等卡终态」四种结局必须分得开

要证的命题（评审 R5/R7：单向依赖不减配、abandoned 要能立刻感知）：
  ① 卡被外部推成成功终态 ⇒ `verdict=pass`（且**不是在卡还没动时就提前返回**）
  ② 卡一直不动 ⇒ 到期 `verdict=stale_no_update`（ESCALATE，不重派）
  ③ 队列出现 `abandoned` ⇒ 立刻 `verdict=dispatch_dead`，**不等满超时**
  ④ 卡是 `rejected` ⇒ `verdict=dead_card`（否决不是完成）
  ⑤ 负控：把终态判定换成「恒 success」⇒ ② 必须变成 pass ⇒ 本判据能区分（不空转）

只读：台账/队列全在 /tmp 副本；不连 Temporal、不建会话。
用法：python3 tools/_test-wait-card-terminal.py（需 venv python，因为要 import wf_worker）
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS, CELLS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


def load_worker():
    spec = importlib.util.spec_from_file_location(
        "wf_worker_mod", os.path.join(ROOT, "tools/flow-sim/wf_worker.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Box:
    def __init__(self, status="open", queue_ev=None):
        self.dir = tempfile.mkdtemp(prefix="wait-")
        self.reg = os.path.join(self.dir, "reg.jsonl")
        self.queue = os.path.join(self.dir, "queue.jsonl")
        self.set_status(status)
        with open(self.queue, "w", encoding="utf-8") as f:
            if queue_ev:
                f.write(json.dumps({"ev": "enqueue", "task_id": "TSK-W"}) + "\n")
                f.write(json.dumps({"ev": queue_ev, "task_id": "TSK-W"}) + "\n")

    def set_status(self, st):
        with open(self.reg, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "TSK-W", "status": st}) + "\n")

    def req(self, timeout=3, poll=1):
        return {"task": "TSK-W", "timeout": timeout, "poll": poll,
                "registry": self.reg, "queue": self.queue}

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def main():
    print("=" * 72)
    print("判据：等卡终态四态分明")
    print("=" * 72)
    m = load_worker()

    # ① 已成功终态 ⇒ pass
    b = Box("done")
    out = m.wait_card_terminal(b.req())
    cell("① 卡已是成功终态 ⇒ pass", out.get("verdict") == "pass", "verdict=%s" % out.get("verdict"))
    b.close()

    # ② 卡不动 ⇒ stale_no_update（且确实等到接近超时）
    b = Box("open")
    t0 = time.time()
    out = m.wait_card_terminal(b.req(timeout=3, poll=1))
    dur = time.time() - t0
    cell("② 卡不动 ⇒ 到期 stale_no_update（等满超时，不提前返回）",
         out.get("verdict") == "stale_no_update" and dur >= 2.5,
         "verdict=%s 耗时=%.1fs" % (out.get("verdict"), dur))
    b.close()

    # ③ 队列 abandoned ⇒ 立即 dispatch_dead（< 超时）
    b = Box("open", queue_ev="abandoned")
    t0 = time.time()
    out = m.wait_card_terminal(b.req(timeout=10, poll=1))
    dur = time.time() - t0
    cell("③ 队列 abandoned ⇒ 立即 dispatch_dead（不等满超时）",
         out.get("verdict") == "dispatch_dead" and dur < 5,
         "verdict=%s 耗时=%.1fs" % (out.get("verdict"), dur))
    b.close()

    # ④ rejected ⇒ dead_card
    b = Box("rejected")
    out = m.wait_card_terminal(b.req())
    cell("④ 卡 rejected ⇒ dead_card（否决不是完成）",
         out.get("verdict") == "dead_card", "verdict=%s" % out.get("verdict"))
    b.close()

    # ⑤ 负控：把 card_success 改成恒真 ⇒ ② 会变 pass（判据能区分）
    b = Box("open")
    orig = m._wsem.card_success
    try:
        m._wsem.card_success = lambda st: True
        out_mut = m.wait_card_terminal(b.req(timeout=3, poll=1))
    finally:
        m._wsem.card_success = orig
    cell("⑤ 负控：终态判定恒真 ⇒ ② 变成 pass（说明 ② 真在测判定）",
         out_mut.get("verdict") == "pass", "变异后 verdict=%s" % out_mut.get("verdict"))
    b.close()

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
