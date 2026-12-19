#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-reservation-lease.py — 判据：入队即预约（lease）+ 过期可回收（架构席条件②）

要证的命题：
  ① `--enqueue` 必须写 `attempt_epoch=1` 与 `lease_until`（= now + DISPATCH_LEASE_SEC），
     没有预约信息就无法判断"这张卡到底还在不在别人手里"。
  ② lease **未过期**时同指纹再派 ⇒ rc=3（不许重复派）。
  ③ `--reap` 对**已过期**的预约写 `abandoned`（带 attempt_epoch 与原因），
     并把下一次可派的 epoch +1 —— 这是"过期可回收"的唯一合法路径。
  ④ `--reap` 对**未过期**的预约**什么都不做**（不误杀）：只读不写、队列不长。
  ⑤ 负控：把 lease 判断改成"恒未过期" ⇒ ③ 必须红（证明判据测的是判断本身）。

只读：队列/台账全在 /tmp 副本，生产队列不碰。
用法：python3 tools/_test-reservation-lease.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
POLL = os.path.join(ROOT, "tools/dispatch-poll.py")
FAILS, CELLS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


class Box:
    def __init__(self, lease_sec=120):
        self.dir = tempfile.mkdtemp(prefix="lease-")
        self.queue = os.path.join(self.dir, "queue.jsonl")
        self.reg = os.path.join(self.dir, "reg.jsonl")
        with open(self.reg, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "TSK-L", "status": "open"}) + "\n")
        self.lease_sec = lease_sec

    def env(self, lease_sec=None):
        return dict(os.environ, DISPATCH_QUEUE=self.queue, TASK_REGISTRY=self.reg,
                    DISPATCH_LEASE_SEC=str(lease_sec if lease_sec is not None else self.lease_sec),
                    DISPATCH_RUNS=os.path.join(self.dir, "runs.jsonl"))

    def run(self, args, lease_sec=None):
        p = subprocess.run([PY, POLL] + args, capture_output=True, text=True,
                           env=self.env(lease_sec), cwd=ROOT, timeout=120)
        return p.returncode, (p.stdout or "") + (p.stderr or "")

    def events(self):
        return [json.loads(l) for l in open(self.queue, encoding="utf-8") if l.strip()] \
            if os.path.exists(self.queue) else []

    def qlen(self):
        return len(self.events())

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def enqueue(b, spec="f/N1/v1/e0"):
    return b.run(["--enqueue", "--task", "TSK-L", "--seat", "chenzhengqi",
                  "--note", "判据", "--spec-hash", spec, "--require-spec-hash"])


def main():
    print("=" * 72)
    print("判据：预约（lease）+ 过期回收（--reap）")
    print("=" * 72)

    # ① 入队写 epoch 与 lease
    b = Box(lease_sec=120)
    rc, _ = enqueue(b)
    ev = [e for e in b.events() if e.get("ev") == "enqueue"]
    first = ev[-1] if ev else {}
    cell("① 入队写 attempt_epoch=1 且带 lease_until",
         rc == 0 and first.get("attempt_epoch") == 1 and first.get("lease_until"),
         "rc=%d epoch=%s lease=%s" % (rc, first.get("attempt_epoch"), first.get("lease_until")))

    # ② 未过期同指纹再派 ⇒ rc=3
    rc2, _ = enqueue(b)
    cell("② lease 未过期 ⇒ 同指纹再派 rc=3（不重复）", rc2 == 3, "rc=%d" % rc2)

    # ④ 未过期时 --reap 不动作（先测，避免 ③ 把它改脏）
    n0 = b.qlen()
    rc4, out4 = b.run(["--reap"])
    cell("④ lease 未过期 ⇒ --reap 不写任何事件（不误杀）",
         rc4 == 0 and b.qlen() == n0, "rc=%d 队列 %d→%d" % (rc4, n0, b.qlen()))

    # ③ 过期后 --reap 写 abandoned + epoch+1（用 lease=1s 的新盒，enqueue 与 reap 同一 env）
    b3 = Box(lease_sec=1)
    enqueue(b3)
    time.sleep(2)
    rc3, out3 = b3.run(["--reap"])
    ab = [e for e in b3.events() if e.get("ev") == "abandoned"]
    cell("③ lease 过期 ⇒ --reap 写 abandoned（带 epoch/原因/下一 epoch）",
         rc3 == 0 and len(ab) == 1 and ab[0].get("attempt_epoch") == 1
         and ab[0].get("next_attempt_epoch") == 2 and ab[0].get("reap_reason"),
         "rc=%d abandoned=%s" % (rc3, (ab[0] if ab else None)))

    # ③b 回收后同指纹可重派（epoch 2）
    rc5, _ = enqueue(b3)
    ev2 = [e for e in b3.events() if e.get("ev") == "enqueue"]
    cell("③b 回收后同指纹可重派，且 epoch 递增到 2",
         rc5 == 0 and ev2[-1].get("attempt_epoch") == 2,
         "rc=%d epoch=%s" % (rc5, ev2[-1].get("attempt_epoch")))
    b3.close()

    # ⑤ 负控：lease 判断恒"未过期" ⇒ 过期也不再回收（判据测的是判断本身）
    mut = os.path.join(b.dir, "poll-mutant.py")
    src = open(POLL, encoding="utf-8").read()
    mutated = src.replace("    return lu <= _parse_ts(now())", "    return False")
    open(mut, "w", encoding="utf-8").write(mutated)
    b5 = Box(lease_sec=1)
    enqueue(b5)
    time.sleep(2)
    p5 = subprocess.run([PY, mut, "--reap"], capture_output=True, text=True,
                        env=b5.env(1), cwd=ROOT, timeout=120)
    ab5 = [e for e in b5.events() if e.get("ev") == "abandoned"]
    cell("⑤ 负控：lease 判断恒'未过期' ⇒ 过期也不再回收（判据测的是判断本身）",
         mutated != src and not ab5,
         "变异生效=%s 变异后 abandoned=%d rc=%d" % (mutated != src, len(ab5), p5.returncode))
    b5.close()
    b.close()

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
