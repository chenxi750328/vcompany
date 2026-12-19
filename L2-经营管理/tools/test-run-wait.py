#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test-run-wait.py — RUN 等待语义的确定性单测（不依赖真实会话）

防线（2026-11-23 实测事故）：把「等待预算」当「超时判决」用，导致
wait --timeout 5 跑 5 秒就把一次 SLA 240 秒的 RUN 判成 timeout（当天 5 条 RUN 被这样误杀）。
回归判据：
  W1 等待预算用完但未到 SLA ⇒ 状态保持 running + waiting_expired=true（rc 5）
  W2 到了 SLA 且会话仍在跑 ⇒ timeout + timeout_kind=over_sla
  W3 观察到 running 后会话停了 ⇒ completed
用法：python3 tools/test-run-wait.py   rc 0 = 全通过
"""
import importlib.util, io, json, os, sys, tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("rl", os.path.join(BASE, "tools/run-layer.py"))
rl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rl)

tmp = tempfile.mkdtemp(prefix="rl-wait-test-")
STORE = {}


def setup(row, running=False):
    STORE.clear()
    STORE[row["run_id"]] = dict(row)
    rl.rows = lambda: {k: dict(v) for k, v in STORE.items()}
    rl.append = lambda r: STORE.update({r["run_id"]: dict(r)})
    rl.is_running = lambda sid: running
    rl.ledger_patch = lambda *a, **k: None
    rl.attribute_token = lambda *a, **k: None


def iso(seconds_ago):
    import datetime
    return (datetime.datetime.now() - datetime.timedelta(seconds=seconds_ago)).strftime("%Y-%m-%dT%H:%M:%S")


ok = True


def chk(name, cond, got):
    global ok
    ok &= cond
    print(("✅" if cond else "❌") + f" {name}: {got}")


# W1 等待预算用完，未到 SLA
setup({"run_id": "w1", "state": "running", "session": "s", "sla_sec": 600, "started_at": iso(5),
       "deadline_at": iso(-595), "observed_running": True}, running=True)
r = rl.wait_one("w1", timeout_sec=1)
chk("W1 预算用完 ≠ 超时", r.get("state") == "running" and r.get("waiting_expired") is True,
    f"state={r.get('state')} expired={r.get('waiting_expired')} sla_left={r.get('sla_remaining_sec')}")

# W2 SLA 已过期且仍在跑：wait 只观测，不代写 timeout（AC⑧：到点判决归 run 自身）
_dl = iso(60)   # 固定住，避免断言时重新取时间导致漂移
setup({"run_id": "w2", "state": "running", "session": "s", "sla_sec": 60, "started_at": iso(120),
       "deadline_at": _dl, "observed_running": True}, running=True)
r = rl.wait_one("w2", timeout_sec=1)
chk("W2 wait 不代写 timeout（只报 running）", r.get("state") == "running" and r.get("waiting_expired") is True,
    f"state={r.get('state')} expired={r.get('waiting_expired')}")
r2 = rl.enforce_deadline("w2")
chk("W2b 到点判决由 enforce_deadline 写 run_sla",
    (r2 or {}).get("state") == "timeout" and (r2 or {}).get("timeout_kind") == "run_sla"
    and (r2 or {}).get("ended_at") == _dl,
    f"state={(r2 or {}).get('state')} kind={(r2 or {}).get('timeout_kind')} ended={(r2 or {}).get('ended_at')}")

# W3 观察到 running 后会话停了
setup({"run_id": "w3", "state": "running", "session": "s", "sla_sec": 600, "started_at": iso(20),
       "deadline_at": iso(-580), "observed_running": True}, running=False)
r = rl.wait_one("w3", timeout_sec=2)
chk("W3 停了 ⇒ completed", r.get("state") == "completed" and r.get("exit_code") == 0,
    f"state={r.get('state')} exit={r.get('exit_code')}")

print("结果：" + ("全部通过" if ok else "有失败"))
sys.exit(0 if ok else 1)
