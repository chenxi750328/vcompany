#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-rc-split.py — 判据：rc 10/11 与 3 必须分开（总裁裁 TSK-DEC-0900=C）

要证的命题：
  ① 席位/会话解析不出来 ⇒ **10** `E_TARGET_UNRESOLVED`（不是 3）
  ② 目标会话不可投递（归档/不存在）⇒ **10**
  ③ 已入队但投递失败 ⇒ **11** `E_DELIVER_FAILED`（不是 3）
  ④ 调度登记（`--schedule`）遇到不可解析目标 ⇒ **10**
  ⑤ 负控：**重复入队仍是 3**（不许顺手把 3 的语义也搬走，否则调用方彻底分不清）
  ⑥ rc 表头注释必须把 10/11 挪进「已实现」节（声明=实际）

只读：队列/台账/stub ag-chat 全在 /tmp。
用法：python3 tools/_test-rc-split.py
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
POLL = os.path.join(ROOT, "tools/dispatch-poll.py")
FAILS, CELLS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s ✅" % "✅" if ok else "❌", name) if False else
          (("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else "")))


class Box:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="rcsplit-")
        self.queue = os.path.join(self.dir, "q.jsonl")
        self.reg = os.path.join(self.dir, "reg.jsonl")
        with open(self.reg, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "TSK-RC", "status": "open"}) + "\n")
        # 失败版 ag-chat：任何 send 都 rc=1（模拟投递通道坏）
        self.bad_chat = os.path.join(self.dir, "ag-chat-fail.py")
        with open(self.bad_chat, "w", encoding="utf-8") as f:
            f.write("#!/usr/bin/env python3\nimport sys\n"
                    "print('E_INJECTED_DELIVER_FAIL', file=sys.stderr)\nsys.exit(1)\n")
        os.chmod(self.bad_chat, os.stat(self.bad_chat).st_mode | stat.S_IEXEC)

    def env(self, bad_chat=False):
        e = dict(os.environ, DISPATCH_QUEUE=self.queue, TASK_REGISTRY=self.reg,
                 DISPATCH_RUNS=os.path.join(self.dir, "runs.jsonl"),
                 DISPATCH_SCHEDULE=os.path.join(self.dir, "sched.jsonl"),
                 DISPATCH_LEASE_SEC="120")
        if bad_chat:
            e["DISPATCH_AGCHAT"] = self.bad_chat
        return e

    def run(self, args, bad_chat=False):
        p = subprocess.run([PY, POLL] + args, capture_output=True, text=True,
                           env=self.env(bad_chat), cwd=ROOT, timeout=120)
        return p.returncode, (p.stdout or "") + (p.stderr or "")

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def main():
    print("=" * 72)
    print("判据：rc 10/11 与 3 分开（TSK-DEC-0900=C）")
    print("=" * 72)
    b = Box()

    # ① 席位解析不出来
    rc1, out1 = b.run(["--enqueue", "--task", "TSK-RC", "--seat", "不存在的席位",
                       "--note", "判据", "--spec-hash", "f/N1/v1/e0", "--require-spec-hash"])
    cell("① 席位不可解析 ⇒ rc=10（不再是 3）", rc1 == 10, "rc=%d %s" % (rc1, out1.strip()[:90]))

    # ② 目标会话不可投递（给一个不存在的 session）
    rc2, out2 = b.run(["--enqueue", "--task", "TSK-RC", "--session", "session-deadbeefdead",
                       "--note", "判据", "--spec-hash", "f/N1/v1/e0", "--require-spec-hash"])
    cell("② 目标会话不存在/不可投递 ⇒ rc=10", rc2 == 10, "rc=%d %s" % (rc2, out2.strip()[:90]))

    # ③ 投递失败 ⇒ 11（先正常入队，再让 ag-chat 坏掉去 nudge）
    rc3a, _ = b.run(["--enqueue", "--task", "TSK-RC", "--seat", "chenzhengqi",
                     "--note", "判据", "--spec-hash", "f/N1/v1/e0", "--require-spec-hash"])
    rc3, out3 = b.run(["--nudge", "--task", "TSK-RC", "--seat", "chenzhengqi"], bad_chat=True)
    cell("③ 已入队但投递失败 ⇒ rc=11 E_DELIVER_FAILED",
         rc3a == 0 and rc3 == 11, "入队 rc=%d nudge rc=%d %s" % (rc3a, rc3, out3.strip()[:70]))

    # ④ 调度登记遇不可解析目标 ⇒ 10
    rc4, out4 = b.run(["--schedule", "--task", "TSK-RC2", "--seat", "不存在的席位",
                       "--every", "3600", "--note", "判据"])
    cell("④ --schedule 目标不可解析 ⇒ rc=10", rc4 == 10, "rc=%d %s" % (rc4, out4.strip()[:90]))

    # ⑤ 负控：重复入队仍是 3
    rc5, out5 = b.run(["--enqueue", "--task", "TSK-RC", "--seat", "chenzhengqi",
                       "--note", "判据", "--spec-hash", "f/N1/v1/e0", "--require-spec-hash"])
    cell("⑤ 负控：重复入队仍 rc=3（3 的语义没被搬走）", rc5 == 3, "rc=%d" % rc5)

    # ⑥ rc 表声明：10/11 必须在「已实现」节
    src = open(POLL, encoding="utf-8").read()
    head = src.split("# 待实现")[0] if "# 待实现" in src else src.split("rc 表（待实现")[0]
    declared_ok = (" 10  E_TARGET_UNRESOLVED" in head) and (" 11  E_DELIVER_FAILED" in head)
    cell("⑥ rc 表「已实现」节声明了 10/11（声明=实际）", declared_ok,
         "已实现节含 10/11=%s" % declared_ok)

    b.close()
    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
