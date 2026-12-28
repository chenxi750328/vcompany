#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-delivered-revokes-abandoned.py — 判据：delivered 撤销 abandoned，但**过期 epoch 不算数**

背景（架构席条件② / 测试席 J7）：
  at-least-once 语义下，投递结果可能**晚于**回收（reap）到达。两种都是真实事故：
    (a) 同 epoch 的 delivered 到了 ⇒ 撤销本轮的 abandoned（不许把已投成的当"放弃"去重派）；
    (b) **旧 epoch** 的 delivered 迟到（本轮已重派到 epoch=2）⇒ 不许把当期标成 delivered，
        否则下一次派单会以为"已投过"而不再派 = 静默丢单。必须留痕成 stale。

要证的命题：
  ① 同 epoch 迟到 delivered ⇒ 终态 `delivered`，并标 `revoked_abandoned=True`
  ② 旧 epoch 迟到 delivered ⇒ 终态**不是** delivered（保持 queued/abandoned 原状），
     且事件里留 `stale_delivered` 痕迹
  ③ 无 epoch 信息的历史事件（旧格式）⇒ 仍按老行为接受 delivered（向后兼容，不许把历史判红）
  ④ 负控：把 epoch 比较改成恒接受 ⇒ ② 必须红

只读：队列全在 /tmp 副本。
用法：python3 tools/_test-delivered-revokes-abandoned.py
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS, CELLS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


def load_lib(path=None):
    path = path or os.path.join(ROOT, "tools/lib-dispatch-queue.py")
    spec = importlib.util.spec_from_file_location("lib_dq_%d" % abs(hash(path)), path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def fold_of(events):
    lib = load_lib()
    return lib.fold(events)


def main():
    print("=" * 72)
    print("判据：delivered 撤销 abandoned（含 stale epoch 不许冒充当期）")
    print("=" * 72)

    # ① 同 epoch：abandoned(epoch1) 之后 delivered(epoch1) ⇒ delivered + revoked
    ev1 = [
        {"ev": "enqueue", "task_id": "T", "spec_hash": "s1", "session_id": "S",
         "attempt_epoch": 1, "ts": "2026-12-06T10:00:00+08:00"},
        {"ev": "abandoned", "task_id": "T", "spec_hash": "s1", "session_id": "S",
         "attempt_epoch": 1, "next_attempt_epoch": 2, "reap_reason": "lease_expired",
         "ts": "2026-12-06T10:05:00+08:00"},
        {"ev": "delivered", "task_id": "T", "spec_hash": "s1", "session_id": "S",
         "attempt_epoch": 1, "ts": "2026-12-06T10:06:00+08:00"},
    ]
    it = fold_of(ev1).get("T", {})
    cell("① 同 epoch 迟到 delivered ⇒ 终态 delivered 且标 revoked_abandoned",
         it.get("status") == "delivered" and it.get("revoked_abandoned") is True,
         "status=%s revoked=%s" % (it.get("status"), it.get("revoked_abandoned")))

    # ② 旧 epoch：已重派到 epoch2，epoch1 的 delivered 迟到 ⇒ 不许标 delivered
    ev2 = [
        {"ev": "enqueue", "task_id": "T2", "spec_hash": "s1", "session_id": "S",
         "attempt_epoch": 1, "ts": "2026-12-06T10:00:00+08:00"},
        {"ev": "abandoned", "task_id": "T2", "spec_hash": "s1", "session_id": "S",
         "attempt_epoch": 1, "next_attempt_epoch": 2, "reap_reason": "lease_expired",
         "ts": "2026-12-06T10:05:00+08:00"},
        {"ev": "enqueue", "task_id": "T2", "spec_hash": "s1", "session_id": "S",
         "attempt_epoch": 2, "ts": "2026-12-06T10:06:00+08:00"},
        {"ev": "delivered", "task_id": "T2", "spec_hash": "s1", "session_id": "S",
         "attempt_epoch": 1, "ts": "2026-12-06T10:07:00+08:00"},
    ]
    it2 = fold_of(ev2).get("T2", {})
    cell("② 旧 epoch 迟到 delivered ⇒ 不冒充当期（终态不是 delivered）且留 stale 痕",
         it2.get("status") != "delivered"
         and it2.get("attempt_epoch") == 2
         and (it2.get("stale_delivered") or 0) >= 1,
         "status=%s epoch=%s stale=%s" % (it2.get("status"), it2.get("attempt_epoch"),
                                          it2.get("stale_delivered")))

    # ③ 无 epoch 的历史事件 ⇒ 仍接受 delivered（向后兼容）
    ev3 = [
        {"ev": "enqueue", "task_id": "T3", "spec_hash": "s0", "session_id": "S"},
        {"ev": "delivered", "task_id": "T3", "spec_hash": "s0", "session_id": "S"},
    ]
    it3 = fold_of(ev3).get("T3", {})
    cell("③ 历史事件无 epoch ⇒ delivered 仍被接受（不把历史判红）",
         it3.get("status") == "delivered", "status=%s" % it3.get("status"))

    # ④ 负控：把 epoch 比较削弱 ⇒ ② 必须红
    tmp = tempfile.mkdtemp(prefix="revoke-")
    try:
        src = open(os.path.join(ROOT, "tools/lib-dispatch-queue.py"), encoding="utf-8").read()
        mut_path = os.path.join(tmp, "lib-mutant.py")
        # 把「过期 epoch 拒收」的守卫整段删掉（模拟实现退化）
        mutated = src.replace("stale = ev_epoch is not None and cur_epoch and ev_epoch < cur_epoch",
                              "stale = False")
        open(mut_path, "w", encoding="utf-8").write(mutated)
        lib = load_lib(mut_path)
        it4 = lib.fold(ev2).get("T2", {})
        cell("④ 负控：削弱 epoch 守卫 ⇒ 旧 epoch 也被当 delivered（判据真在测守卫）",
             it4.get("status") == "delivered", "变异后 status=%s" % it4.get("status"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
