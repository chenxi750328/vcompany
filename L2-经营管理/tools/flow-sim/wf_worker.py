#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wf-worker.py — Temporal 驱动器（把「节点」当成 activity 跑）

一个 worker 里两样东西：
  ① workflow  Step0Flow：按流程定义（data/workflow/<id>.flow.json）推进节点，
                         判据红走 on_fail 边，返工到 loops.max ⇒ ESCALATE 停下等人。
  ② activity  run_node ：调 node_runner.run_one_node()（**与 sim 驱动器同一个函数**）。
                emit_event：把事件追加到 <run_dir>/chain.json（workflow 里不许直接写盘）。

口径（写给审计）：
  * 引擎不碰模型、不碰会话；它只知道 activity 返回的 verdict。
  * activity 是 at-least-once：可能重复执行，所以每个节点用 (instance, node, visit) 幂等键，
    且交付件/exec.jsonl 都是 append-only 的"末行胜"。
  * 引擎状态真源 = Temporal history；chain.json 是投影（给 8770 看板用，只读）。

用法：
  python3 tools/flow-sim/wf-worker.py --task-queue step0 --address localhost:7234
"""
import argparse
import asyncio
import json
import os
import sys

from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.worker import Worker

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import node_runner  # noqa: E402

import importlib.util as _ilu
_ws_spec = _ilu.spec_from_file_location("wf_semantics",
                                        os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                     "..", "wf-semantics.py"))
_wsem = _ilu.module_from_spec(_ws_spec)
_ws_spec.loader.exec_module(_wsem)

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DISPATCH_POLL = os.path.join(ROOT, "tools", "dispatch-poll.py")
TASK_QUEUE = os.environ.get("WF_TASK_QUEUE") or "step0"


# ─────────────────────────── activity ───────────────────────────
@activity.defn
def run_node(req: dict) -> dict:
    """执行一个节点：内部就是 sim 驱动器用的那个 run_one_node。

    ★ 必须是**同步 def**（评审 D5）：Temporal 对 async activity 的 heartbeat 会
      `asyncio.create_task`，而 run_one_node 是阻塞调用（槽位等 600s + 轮询），
      在非事件循环线程里会 `RuntimeError: no running event loop`；
      同步 activity 走 SharedHeartbeatSender，线程安全。
    ★ 执行期异常（建会话/选模型/推理口不可用）**不许**把整实例打成 FAILED（评审 F4）：
      映射成 verdict=exec_error ⇒ 进 on_fail/ESCALATE。
    """
    from types import SimpleNamespace
    p = SimpleNamespace(
        node=req["node"], run_dir=req["run_dir"], brief_file=req["brief_file"],
        timeout=int(req.get("timeout", 600)), poll=int(req.get("poll", 5)),
        provider=req.get("provider", "ollama"), model=req.get("model", "qwen3.8:27b-32k"),
        no_judge=bool(req.get("no_judge")), precheck_cmd=req.get("precheck_cmd"),
        context_dir=req.get("context_dir"), backend=req.get("backend", "dsh"),
        dry_run=bool(req.get("dry_run")), feedback_file=req.get("feedback_file"))
    try:
        rc, row = node_runner.run_one_node(p, heartbeat=activity.heartbeat)
    except Exception as e:                                     # noqa: BLE001
        return {"rc": 9, "row": {"node": req["node"], "verdict": "exec_error",
                                 "why": "%s: %s" % (type(e).__name__, str(e)[:300])}}
    return {"rc": rc, "row": row}


@activity.defn
def dispatch_node(req: dict) -> dict:
    """引擎派单（下行接口 A1）：调真件 dispatch-poll --enqueue，必须带 spec_hash。

    为什么由引擎自己做（而不是外部进程读 cursor 再派）：visit/epoch 只存在于 workflow 内存，
    落成文件就是第二个真源（评审架构席 R4 明确否掉 cursor.json 方案）。
    rc 语义按 dispatch-poll 的 rc 表：0 成功｜3 同指纹已存在（**按成功处理**）｜
    10 席位不可解析｜11 投递失败｜12 缺 spec_hash｜13 卡非 open。
    """
    import subprocess
    argv = [sys.executable, DISPATCH_POLL, "--enqueue", "--task", req["task"],
            "--seat", req["seat"], "--note", req.get("note") or "wf dispatch",
            "--spec-hash", req["spec_hash"], "--require-spec-hash"]
    p = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    out = (p.stdout or "") + (p.stderr or "")
    code = {0: "OK", 3: "DUPLICATE", 10: "E_TARGET_UNRESOLVED", 11: "E_DELIVER_FAILED",
            12: "E_SPEC_HASH_MISSING", 13: "E_STATUS_NOT_OPEN"}.get(p.returncode, "E_OTHER")
    return {"rc": p.returncode, "code": code, "ok": p.returncode in (0, 3), "out": out[-300:]}


@activity.defn
def wait_card_terminal(req: dict) -> dict:
    """等卡终态（上行接口 B1）：轮询台账 + 同时看队列是否已死；执行期持续心跳。

    三种结局分开（不许合并成一个"超时"）：
      卡成功终态     ⇒ verdict=pass
      卡否决/撤回     ⇒ verdict=dead_card（走 on_fail，不当完成）
      队列 abandoned/failed ⇒ verdict=dispatch_dead（立即返回，不空等满超时）
      到期仍无变化    ⇒ verdict=stale_no_update（ESCALATE，不重派）
    """
    import time as _t
    deadline = _t.time() + int(req.get("timeout", 1800))
    poll = int(req.get("poll", 10))
    last = None
    while _t.time() < deadline:
        try:
            activity.heartbeat()
        except Exception:
            pass
        rows, _bad = _wsem.load_ledger_last(req.get("registry"))
        st = (rows.get(req["task"]) or {}).get("status")
        last = st
        if _wsem.card_success(st):
            return {"rc": 0, "verdict": "pass", "status": st}
        if _wsem.card_dead(st):
            return {"rc": 3, "verdict": "dead_card", "status": st}
        ev = _last_queue_ev(req["task"], req.get("queue"))
        if ev in ("abandoned", "failed"):
            return {"rc": 4, "verdict": "dispatch_dead", "queue_ev": ev}
        _t.sleep(poll)
    return {"rc": 2, "verdict": "stale_no_update", "status": last}


def _last_queue_ev(task, queue_path=None):
    queue_path = queue_path or os.environ.get("DISPATCH_QUEUE") or os.path.join(ROOT, "data/dispatch/queue.jsonl")
    last = None
    try:
        with open(queue_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if e.get("task_id") == task:
                    last = e.get("ev")
    except FileNotFoundError:
        return None
    return last


@activity.defn
async def load_flow(rel_path: str) -> dict:
    """workflow 里不许碰文件系统（Temporal 沙箱限制）⇒ 读定义也走 activity。"""
    return json.load(open(os.path.join(ROOT, rel_path), encoding="utf-8"))


def project_chain(run_dir, root=None):
    """把 chain.jsonl 投影成 chain.json（看板 8770 只读这份）。

    投影是**派生**：坏行跳过、失败不抛（投影坏了看板会空，但主流程不许被它拖死）。
    """
    root = root or ROOT
    rd = run_dir if os.path.isabs(run_dir) else os.path.join(root, run_dir)
    jl = os.path.join(rd, "chain.jsonl")
    pj = os.path.join(rd, "chain.json")
    events = []
    try:
        with open(jl, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue                      # 半行/坏行：跳过，不抛
    except OSError:
        events = []
    try:
        tmp = pj + ".tmp.%d" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(events, f, ensure_ascii=False, indent=1)
        os.replace(tmp, pj)
    except OSError:
        pass                                      # 投影失败不阻塞主流程
    return pj


@activity.defn
async def emit_event(ev: dict) -> str:
    """把引擎事件**追加**进 chain.jsonl（append-only + flock），再刷新 chain.json 投影。

    为什么不能像原来那样"读 chain.json 全文 → append → 整份重写"：
    实测并发 50 条时读改写只剩 1 条（判据 ⑤ 负控复现：丢 49 条），进程被杀还会留半个文件。
    """
    import fcntl
    import time as _tw
    run_dir = os.path.join(ROOT, ev["run_dir"])
    os.makedirs(run_dir, exist_ok=True)
    jl = os.path.join(run_dir, "chain.jsonl")
    rec = dict(ev)
    rec.setdefault("ts", _tw.strftime("%Y-%m-%dT%H:%M:%S"))
    # 追加失败必须显式报错：chain.jsonl 是真源，静默吞错（except OSError: pass）
    # 意味着事件丢了没人知道（ENOSPC / 路径被占等必须暴露到内核层）。
    # 投影（chain.json）失败由 project_chain 自行兜住、不阻塞主流程 —— 只有那一层可吞。
    with open(jl, "a", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    project_chain(ev["run_dir"])
    return jl


# ─────────────────────────── workflow ───────────────────────────
@workflow.defn
class Step0Flow:
    def __init__(self):
        self.decision = None
        self.cursor = None
        self.trail = []

    @workflow.signal
    async def human_decision(self, approved: bool):
        self.decision = {"approved": bool(approved)}

    @workflow.query
    def status(self) -> dict:
        return {"cursor": self.cursor, "trail": self.trail, "waiting_decision": self.decision is not None}

    @workflow.run
    async def run(self, spec: dict) -> dict:
        flow = await workflow.execute_activity(load_flow, spec["flow_def"],
                                               start_to_close_timeout=_t(60))
        nodes = {n["id"]: n for n in flow["nodes"]}
        order = [n["id"] for n in flow["nodes"]]
        loops = {l["id"]: l for l in flow.get("loops") or []}
        visits = {}
        cur = spec.get("start") or order[0]
        await workflow.execute_activity(emit_event, {"run_dir": spec["run_dir"],
                                                     "type": "INSTANCE_START", "node": cur},
                                        start_to_close_timeout=_t(60))
        while cur and cur != "DONE":
            node = nodes.get(cur)
            if node is None:
                goto = await workflow.execute_activity(
                    emit_event, {"run_dir": spec["run_dir"], "type": "BLOCKED", "node": cur,
                                 "verdict": "DEF_ERROR"}, start_to_close_timeout=_t(60))
                return {"final": "DEF_ERROR", "reason": "节点不存在：%s" % cur, "trail": self.trail}
            visits[cur] = visits.get(cur, 0) + 1
            self.cursor = cur
            await workflow.execute_activity(
                emit_event, {"run_dir": spec["run_dir"], "type": "NODE_START", "node": cur,
                             "visit": visits[cur]}, start_to_close_timeout=_t(60))
            res = await workflow.execute_activity(
                run_node,
                {"node": cur, "run_dir": spec["run_dir"],
                 "brief_file": "%s/%s.txt" % (spec["brief_dir_abs"], cur),
                 "provider": spec.get("provider", "ollama"),
                 "model": spec.get("model", "qwen3.8:27b-32k"),
                 "backend": spec.get("backend", "dsh"),
                 "timeout": int(spec.get("timeout", 600)),
                 "context_dir": spec["run_dir_abs"]},
                start_to_close_timeout=_t(int(spec.get("timeout", 600)) + 300),
                heartbeat_timeout=_t(int(spec.get("timeout", 600)) + 120),
                retry_policy=_retry())
            verdict = (res.get("row") or {}).get("verdict")
            await workflow.execute_activity(
                emit_event, {"run_dir": spec["run_dir"], "type": "NODE_END", "node": cur,
                             "verdict": verdict, "rc": res.get("rc")},
                start_to_close_timeout=_t(60))
            self.trail.append({"node": cur, "visit": visits[cur], "verdict": verdict})
            if verdict == "pass":
                nxt = (node.get("on_pass") or {}).get("to")
                cur = None if nxt in (None, "DONE") else nxt
                continue
            edge = self._pick_fail_edge(node, loops, visits, cur)
            if edge is None:
                self.decision = None
                await workflow.execute_activity(
                    emit_event, {"run_dir": spec["run_dir"], "type": "BLOCKED", "node": cur,
                                 "verdict": verdict}, start_to_close_timeout=_t(60))
                await workflow.execute_activity(
                    emit_event, {"run_dir": spec["run_dir"], "type": "ESCALATE", "node": cur},
                    start_to_close_timeout=_t(60))
                await workflow.wait_condition(lambda: self.decision is not None)
                if not (self.decision or {}).get("approved"):
                    return {"final": "REJECTED", "node": cur, "trail": self.trail}
                self.decision = None
                continue
            to = edge["to"]
            await workflow.execute_activity(
                emit_event, {"run_dir": spec["run_dir"], "type": "LOOP", "node": cur, "to": to,
                             "reason": edge.get("when", "")}, start_to_close_timeout=_t(60))
            cur = to
        await workflow.execute_activity(emit_event, {"run_dir": spec["run_dir"],
                                                     "type": "INSTANCE_END", "final": "DONE"},
                                        start_to_close_timeout=_t(60))
        return {"final": "DONE", "trail": self.trail}

    def _pick_fail_edge(self, node, loops, visits, cur):
        """on_fail 命中项；返工次数到 loops.max 就不给边 ⇒ 上层 ESCALATE。"""
        for e in node.get("on_fail") or []:
            to = e.get("to")
            if not to:
                continue
            lim = None
            for lp in loops.values():
                if lp.get("from") == to and lp.get("to") == cur:
                    lim = lp.get("max")
            if lim is not None and visits.get(cur, 0) >= lim:
                continue
            return e
        return None


def _now():
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _t(sec):
    from datetime import timedelta
    return timedelta(seconds=sec)


def _retry():
    from temporalio.common import RetryPolicy
    return RetryPolicy(maximum_attempts=1)


async def main_async(a):
    client = await Client.connect(a.address)
    # 同步 activity 必须配 activity_executor（Temporal 硬要求：否则 ValueError）。
    # 线程数 = 并发上限：本地 27B/QW 并发 ≤2（规则 R-20261185），且槽位本就只有 2 个。
    from concurrent.futures import ThreadPoolExecutor
    ex = ThreadPoolExecutor(max_workers=int(a.max_workers))
    worker = Worker(client, task_queue=a.task_queue,
                    workflows=[Step0Flow], activities=[run_node, emit_event, load_flow, dispatch_node, wait_card_terminal],
                    activity_executor=ex)
    print(json.dumps({"ok": True, "worker": "started", "address": a.address,
                      "task_queue": a.task_queue}, ensure_ascii=False), flush=True)
    await worker.run()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--address", default="localhost:7234")
    ap.add_argument("--task-queue", default=TASK_QUEUE)
    ap.add_argument("--max-workers", type=int, default=int(os.environ.get("WF_MAX_WORKERS", "2")),
                    help="activity 线程数（本地模型并发 ≤2）")
    a = ap.parse_args()
    asyncio.run(main_async(a))


if __name__ == "__main__":
    main()
