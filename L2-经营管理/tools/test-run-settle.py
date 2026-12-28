#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test-run-settle.py — settle（RUN 表定期结算）的确定性单测

为什么要它：settle 是"没人 wait 时也能把 RUN 推进到终态"的唯一路径，
判错会让 RUN 表长期挂着 running（实测陈正秋探针 SLA 100s 挂了 20 分钟）。
四类判定 + 超时三分：
  S1 会话已停 + 观察到 running ⇒ completed
  S2 会话已停 + 从未 running 且 >15s ⇒ cannot_start
  S3 仍在跑 + 过 SLA ⇒ timeout(over_sla)
  S4 仍在跑 + 未过 SLA 但会话文件 30 分钟没动 ⇒ timeout(no_event_stall)
用法：python3 tools/test-run-settle.py   rc 0 = 全通过
"""
import importlib.util, io, json, os, sys, tempfile, datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("rl", os.path.join(BASE, "tools/run-layer.py"))
rl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rl)

STORE, CALLS = {}, {"patched": 0, "attributed": 0}


def iso(seconds_ago):
    return (datetime.datetime.now() - datetime.timedelta(seconds=seconds_ago)).strftime("%Y-%m-%dT%H:%M:%S")


def run_settle(row, running, idle_min):
    STORE.clear()
    STORE[row["run_id"]] = dict(row)
    rl.rows = lambda: {k: dict(v) for k, v in STORE.items()}
    rl.append = lambda r: STORE.update({r["run_id"]: dict(r)})
    # TSK-DEL-0465 重构后 reconcile 走 sessions_cached()（不再直调 is_running）⇒ 两个都打桩，
    # 否则本测试测的是"网关里没有 x ⇒ 已停"，S3/S4/S5 会被误判 completed。
    rl.is_running = lambda sid: running
    rl.sessions_cached = lambda: {"x": {"sid": "x", "running": running}}
    rl.sessions = lambda: {"x": {"sid": "x", "running": running}}
    rl.session_idle_min = lambda sid: idle_min
    rl.ledger_patch = lambda *a, **k: CALLS.__setitem__("patched", CALLS["patched"] + 1)
    real_append = rl.append
    rl.append = lambda r: (real_append(r), STORE.update({r["run_id"]: dict(r)}))
    rl.attribute_token = lambda *a, **k: CALLS.__setitem__("attributed", CALLS["attributed"] + 1)
    buf = io.StringIO()
    import contextlib
    with contextlib.redirect_stdout(buf):
        rl.cmd_settle(None)
    return STORE[row["run_id"]]


ok = True


def chk(name, got, expect):
    global ok
    good = all(got.get(k) == v for k, v in expect.items())
    ok &= good
    print(("✅" if good else "❌") + f" {name}: " + ", ".join(f"{k}={got.get(k)!r}" for k in expect))


r = run_settle({"run_id": "s1", "state": "running", "session": "x", "sla_sec": 600, "started_at": iso(30),
                "deadline_at": iso(-570), "observed_running": True}, running=False, idle_min=1)
chk("S1 会话已停 ⇒ completed", r, {"state": "completed", "exit_code": 0})

r = run_settle({"run_id": "s2", "state": "starting", "session": "x", "sla_sec": 600, "started_at": iso(60),
                "deadline_at": iso(-540), "observed_running": False}, running=False, idle_min=1)
chk("S2 从未 running 且 >15s ⇒ cannot_start", r, {"state": "cannot_start", "exit_code": 3})

r = run_settle({"run_id": "s3", "state": "running", "session": "x", "sla_sec": 60, "started_at": iso(300),
                "deadline_at": iso(240), "observed_running": True}, running=True, idle_min=1)
chk("S3 过 SLA ⇒ run_sla（统一到 enforce_deadline 口径）", r, {"state": "timeout", "timeout_kind": "run_sla"})

r = run_settle({"run_id": "s4", "state": "running", "session": "x", "sla_sec": 3600, "started_at": iso(600),
                "deadline_at": iso(-3000), "observed_running": True}, running=True, idle_min=30)
chk("S4 未过 SLA 但 30min 无事件 ⇒ no_event_stall", r, {"state": "timeout", "timeout_kind": "no_event_stall"})

r = run_settle({"run_id": "s5", "state": "running", "session": "x", "sla_sec": 3600, "started_at": iso(600),
                "deadline_at": iso(-3000), "observed_running": True}, running=True, idle_min=2)
chk("S5 正常在跑 ⇒ 不结算", r, {"state": "running"})

print("结果：" + ("全部通过" if ok else "有失败"))
sys.exit(0 if ok else 1)
