#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-scheduler-designate-idem.py — tools/scheduler-designate.py 的投递幂等与幽灵单判据（四阶自证）。

为什么有这个件（2026-12-05 02:2x 实测）：
  `scheduler-designate --emit-event` 的正文里有「生成于 <ts>」，而指纹算的是**原始正文**，
  键却用 sched_canon 规范化过 —— 同一份逻辑事件两种编码，一半规范化一半不规范化 ⇒
  判重条件 (key 同 AND 正文同) 永不成立 ⇒ **每调一次就投一次**。
  实测生产：TSK-DEL-0441 与 TSK-FT-SCHED 各被投 15 封，其中一张单台账里根本不存在（幽灵单）。

四阶（缺一不算过）：
  阶1 真单首投 ⇒ 真发 1 次、台账落 1 行
  阶2 同逻辑事件隔 1s 重投（正文时间戳已变）⇒ **必须跳过**，发送次数仍为 1  ← 本条就是缺陷本体
  阶3 幽灵单（台账没有、白名单外）⇒ E_TASK_PHANTOM 拒发，发送次数不变
  阶4 不同单 ⇒ 必须放行（证明去重没过度）

阶2 反向自证（两个方向）：①只差易变片段（生成于 <ts>）⇒ 指纹必须**相同**；
  ②语义变了（换了任务号）⇒ 指纹必须**不同**。少任何一个方向，这个判据就可能是"恒定相等"的假绿。

用法：python3 tools/_test-scheduler-designate-idem.py  ⇒ rc=0 全过
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "scheduler-designate.py")
DP = os.path.join(ROOT, "tools", "dispatch-poll.py")

STUB = '''import json, os
open(os.environ["STUB_LOG"], "a").write("call\\n")
print(json.dumps({"ok": True, "code": 2, "chat_id": "chat-stub", "state": "deferred", "delivered": False}))
'''

ok = []


def rep(name, cond, extra=""):
    ok.append(cond)
    print(("  ✅ " if cond else "  ❌ ") + name + (("  " + extra) if extra else ""))


def main():
    td = tempfile.mkdtemp(prefix="sd-idem-")
    try:
        reg = os.path.join(td, "reg.jsonl")
        with open(reg, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "TSK-DEL-T1", "status": "open", "owner_seat": "x"},
                               ensure_ascii=False) + "\n")
        cfg = os.path.join(td, "cfg.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump({"active_scheduler": {"seat": "陈正齐", "ag": "chenzhengqi",
                                            "session_id": "session-x"},
                       "event_channel": {"delivery": "defer",
                                         "sender_by": "scheduler-designate"}}, f, ensure_ascii=False)
        stub = os.path.join(td, "stub.py")
        with open(stub, "w", encoding="utf-8") as f:
            f.write(STUB)
        log = os.path.join(td, "stub.log")
        open(log, "w").close()
        ledger = os.path.join(td, "led.jsonl")
        env = dict(os.environ, STUB_LOG=log, SCHEDULER_CFG=cfg, SCHED_EVENT_LEDGER=ledger,
                   TASK_REGISTRY=reg, DISPATCH_REGISTRY=reg)

        def calls():
            return sum(1 for _ in open(log, encoding="utf-8"))

        def emit(task):
            return subprocess.run([sys.executable, TOOL, "--emit-event", "--task", task,
                                   "--agchat", stub],
                                  capture_output=True, text=True, env=env, timeout=120)

        # 阶1
        r1 = emit("TSK-DEL-T1")
        n1 = calls()
        rows1 = sum(1 for _ in open(ledger, encoding="utf-8")) if os.path.exists(ledger) else 0
        rep("阶1 真单首投 ⇒ rc∈{0,2}（2=已受理）、发送 1 次、台账 1 行", r1.returncode in (0, 2) and n1 == 1 and rows1 == 1,
            "rc=%d 次数=%d 台账=%d" % (r1.returncode, n1, rows1))

        # 阶2：隔 1s 重投同一逻辑事件（正文里的「生成于」变了）
        time.sleep(1.05)
        r2 = emit("TSK-DEL-T1")
        n2 = calls()
        skipped = ("已投递" in (r2.stdout or "")) or ("跳过" in (r2.stdout or ""))
        rep("阶2 同逻辑事件重投（正文时间戳已变）⇒ 跳过、发送次数仍 1", n2 == 1 and skipped,
            "次数=%d 跳过=%s" % (n2, skipped))

        # 阶2 的反向自证：原始指纹必须不等、规范化指纹必须相等
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import importlib.util as ilu
        spec = ilu.spec_from_file_location("dp_idem_test", DP)
        dp = ilu.module_from_spec(spec)
        spec.loader.exec_module(dp)
        a = "[调度事件] 任务=X\n\n触发源：scheduler-designate ｜ 生成于 2026-12-05T02:00:00+08:00\n"
        b = "[调度事件] 任务=X\n\n触发源：scheduler-designate ｜ 生成于 2026-12-05T02:09:59+08:00\n"
        c = "[调度事件] 任务=Y\n\n触发源：scheduler-designate ｜ 生成于 2026-12-05T02:00:00+08:00\n"
        volatile_same = dp.sched_body_sha16(a) == dp.sched_body_sha16(b)
        semantic_diff = dp.sched_body_sha16(a) != dp.sched_body_sha16(c)
        rep("阶2-反 易变片段不影响指纹 / 语义变了指纹必变（两个方向都要成立）",
            volatile_same and semantic_diff,
            "易变相同=%s 语义不同=%s" % (volatile_same, semantic_diff))

        # 阶3：幽灵单
        r3 = emit("TSK-FT-SCHED")
        n3 = calls()
        rep("阶3 幽灵单 ⇒ E_TASK_PHANTOM 拒发、发送次数不变",
            n3 == 1 and "E_TASK_PHANTOM" in ((r3.stdout or "") + (r3.stderr or "")),
            "次数=%d 码=%s" % (n3, "E_TASK_PHANTOM" if "E_TASK_PHANTOM" in ((r3.stdout or "") + (r3.stderr or "")) else "-"))

        # 阶4：不同单必须放行（去重不许过度）
        with open(reg, "a", encoding="utf-8") as f:
            f.write(json.dumps({"id": "TSK-DEL-T2", "status": "open", "owner_seat": "x"},
                               ensure_ascii=False) + "\n")
        r4 = emit("TSK-DEL-T2")
        n4 = calls()
        rep("阶4 另一张单 ⇒ 放行、发送次数 1→2", r4.returncode in (0, 2) and n4 == 2, "次数=%d rc=%d" % (n4, r4.returncode))
    finally:
        shutil.rmtree(td, ignore_errors=True)

    print("\n自证：%d/%d 通过" % (sum(1 for x in ok if x), len(ok)))
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
