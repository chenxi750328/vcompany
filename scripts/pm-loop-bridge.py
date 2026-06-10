#!/usr/bin/env python3
"""PO loop 桥 — 0 TOKEN；轮询 .pm-loop-sentinel.jsonl，stdout 打印哨兵唤醒 PO。

用法（Cursor 后台 shell + notify_on_output）：
  python3 scripts/pm-loop-bridge.py
  pattern: ^AGENT_LOOP_WAKE_po

与 data/.pm-brain-wake.json 双轨：文件兜底，stdout 事件门控。
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
_SCRIPTS = VC / "scripts"
SENTINEL_LOG = VC / "data" / ".pm-loop-sentinel.jsonl"
QUEUE_LOG = VC / "data" / ".pm-dispatch-queue.jsonl"
STATE = VC / "data" / ".pm-loop-bridge.state"
WAKE = VC / "data" / ".pm-brain-wake.json"
SENTINEL = "AGENT_LOOP_WAKE_po"
POLL = int(os.environ.get("PM_LOOP_POLL_SEC", "10"))
HEALTH_EVERY = int(os.environ.get("PM_LOOP_HEALTH_EVERY", "30"))


def log(msg: str) -> None:
    ts = datetime.now().astimezone().strftime("%H:%M:%S")
    print(f"[{ts}] [pm-loop-bridge] {msg}", flush=True)


def load_state() -> dict:
    if not STATE.is_file():
        return {"offset": 0, "queue_offset": 0, "last_ts": None}
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"offset": 0, "queue_offset": 0, "last_ts": None}


def save_state(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


def emit_wake(row: dict) -> None:
    payload = {
        "reason": row.get("reason"),
        "issueId": row.get("issueId"),
        "flowId": row.get("flowId"),
        "stepId": row.get("stepId"),
        "wakeFile": row.get("wakeFile") or str(WAKE),
        "prompt": (row.get("prompt") or "")[:300],
        "ts": row.get("ts"),
    }
    print(f"{SENTINEL} " + json.dumps(payload, ensure_ascii=False), flush=True)


def drain_sentinel(st: dict) -> int:
    if not SENTINEL_LOG.is_file():
        return 0
    offset = int(st.get("offset") or 0)
    data = SENTINEL_LOG.read_bytes()
    if offset > len(data):
        offset = 0
    chunk = data[offset:].decode("utf-8", errors="replace")
    lines = [ln for ln in chunk.splitlines() if ln.strip()]
    n = 0
    for line in lines:
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        emit_wake(row)
        n += 1
        st["last_ts"] = row.get("ts")
    if lines:
        st["offset"] = len(data)
    return n


def drain_queue_wake(st: dict) -> int:
    """队列有新 spawn_dispatch 且尚无 wake 时，补写 wake + 哨兵（0-token 兜底）。"""
    if not QUEUE_LOG.is_file():
        return 0
    qoff = int(st.get("queue_offset") or 0)
    data = QUEUE_LOG.read_bytes()
    if qoff >= len(data):
        return 0
    chunk = data[qoff:].decode("utf-8", errors="replace")
    lines = [ln for ln in chunk.splitlines() if ln.strip()]
    if not lines:
        return 0
    last = None
    for line in lines:
        try:
            last = json.loads(line)
        except json.JSONDecodeError:
            continue
    st["queue_offset"] = len(data)
    if not last or last.get("action") not in (
        "ag_dispatch",
        "scheduler_dispatch",
        "spawn_dispatch",
        "bridge_dispatch",
        "flow_dispatch",
    ):
        return 0
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    from pm_wake_store import write_pm_wake  # noqa: E402

    write_pm_wake(
        {
            "reason": "queue_dispatch",
            "action": "po_triage",
            "issueId": last.get("issueId"),
            "flowId": last.get("flowId"),
            "stepId": last.get("stepId"),
            "instruction": f"处理 PO 队列最新条目 action={last.get('action')}",
            "queue_tail": last,
        }
    )
    return 1


def run_dual_debate_tick() -> None:
    """双模型互搏：有 pending 议题时自动发起 cursor-agent vs DeepSeek。"""
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    try:
        from vp_debate_dual_lib import tick_debate_queue  # noqa: E402
        results = tick_debate_queue()
        for r in results:
            log(f"dual_debate {r.get('debateId')} pro={len(r.get('pro',{}).get('output',''))}c con={len(r.get('con',{}).get('output',''))}c")
    except Exception as e:
        log(f"dual_debate error: {e}")


def run_wo_advance() -> None:
    """工单 DAG 推进：节点完成后自动触发下一步。"""
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    try:
        from wo_advance_lib import tick_all_active_wos  # noqa: E402
        results = tick_all_active_wos()
        for r in results:
            if r.get("actions"):
                log(f"wo_advance {r['woId']} status={r['status']} actions={r['actions']}")
    except Exception as e:
        log(f"wo_advance error: {e}")


def run_health_cycle(tick: int) -> None:
    if tick % HEALTH_EVERY != 0:
        return
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    try:
        from health_steward_lib import run_cycle  # noqa: E402

        out = run_cycle()
        if not out.get("skipped"):
            hw = out.get("healthWo") or {}
            if hw.get("skipped"):
                pass
            elif hw.get("executed"):
                ex = hw.get("executed") or {}
                log(
                    f"health cycle 打卡 exit={ex.get('exitCode')} "
                    f"done={hw.get('clockInDone')} readyForFlow={out.get('readyForFlow')}"
                )
            else:
                log(f"health cycle readyForFlow={out.get('readyForFlow')} failed={out.get('failed')}")
    except Exception as e:
        log(f"health cycle error: {e}")


def run_dispatch_drain() -> dict | None:
    """基础设施：ag_dispatch.tick 排水（实现细节不暴露给 bridge）。"""
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    try:
        from ag_dispatch import tick as ag_dispatch_tick  # noqa: E402

        return ag_dispatch_tick()
    except Exception as e:
        log(f"ag_dispatch drain error: {e}")
        return {"ok": False, "error": str(e)}


def main() -> None:
    os.makedirs(VC / "data", exist_ok=True)
    log(f"up; poll={POLL}s; sentinel={SENTINEL_LOG}")
    tick = 0
    if "--once" in sys.argv:
        st = load_state()
        n = drain_sentinel(st) + drain_queue_wake(st)
        save_state(st)
        run_health_cycle(HEALTH_EVERY)
        if n:
            run_dispatch_drain()
        log(f"once emitted={n}")
        return
    while True:
        tick += 1
        st = load_state()
        n = drain_sentinel(st) + drain_queue_wake(st)
        save_state(st)
        run_health_cycle(tick)
        run_wo_advance()
        run_dual_debate_tick()
        if n:
            log(f"emitted {n} sentinel(s)")
            run_dispatch_drain()
        time.sleep(POLL)


if __name__ == "__main__":
    main()
