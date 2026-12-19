#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""concurrency-probe.py — 实测「引擎会不会并发调用两个 task run」

workflow 里 asyncio.gather 两个 activity（=两个节点并发），每个 activity 调 runtime-exec（真会话）。
判据：两段执行的 [started_at, ended_at] 是否**时间重叠**；再叠加网关侧 running=true 的同时刻证据。
"""
import asyncio, json, os, subprocess, sys, time
from datetime import timedelta
from temporalio import workflow, activity
from temporalio.client import Client
from temporalio.worker import Worker

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

@activity.defn
async def run_node_conc(payload: dict) -> dict:
    cmd = [sys.executable, os.path.join(ROOT, "tools/flow-sim/runtime-exec.py"),
           "--node", payload["node"], "--run-dir", payload["run_dir"],
           "--brief-file", payload["brief"], "--timeout", "900", "--no-judge",
           "--provider", "ollama", "--model", "qwen3.8:27b-64k"]
    # ★ 必须丢到线程里跑：subprocess.run 是阻塞调用，直接写在 async activity 里会
    #   卡住 worker 的事件循环 ⇒ 引擎虽然并发派了两个 task，实际被串行执行。
    p = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True, timeout=1000, cwd=ROOT)
    last = [l for l in p.stdout.strip().split("\n") if l.startswith("{")]
    return json.loads(last[-1]) if last else {"verdict": "error", "stderr": p.stderr[-300:]}

@workflow.defn
class ConcFlow:
    @workflow.run
    async def run(self, params: dict) -> dict:
        # ★ 并发由 workflow 代码显式声明（Temporal 不自动并行）
        results = await asyncio.gather(
            workflow.execute_activity(run_node_conc, {**params["a"]}, start_to_close_timeout=timedelta(seconds=1200)),
            workflow.execute_activity(run_node_conc, {**params["b"]}, start_to_close_timeout=timedelta(seconds=1200)),
        )
        return {"rows": results}

async def main():
    cfg = json.load(open(sys.argv[1], encoding="utf-8"))
    c = await Client.connect("localhost:7234")
    wid = "WF-CONC-" + str(int(time.time()))
    async with Worker(c, task_queue="conc", workflows=[ConcFlow], activities=[run_node_conc]):
        h = await c.start_workflow(ConcFlow.run, cfg, id=wid, task_queue="conc")
        r = await h.result()
    print(json.dumps({"workflow_id": wid, **r}, ensure_ascii=False, indent=1))

if __name__ == "__main__":
    asyncio.run(main())
