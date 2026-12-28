#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""interp-temporal-rt.py — 引擎(Temporal) ↔ 我们 RUNTIME 的集成验证

workflow 只做调度：把节点交给 activity；activity 调 runtime-exec.py（真会话 + 真交付 + 独立判据）。
结论回填引擎，由引擎决定走向（pass → on_pass；fail → 返工/升级）。
"""
import asyncio, json, os, subprocess, sys
from datetime import timedelta
from temporalio import workflow, activity
from temporalio.client import Client
from temporalio.worker import Worker

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FLOW = json.load(open(os.path.join(ROOT, "data/workflow/step0-ft.flow.v2.json"), encoding="utf-8"))
NODES = {n["id"]: n for n in FLOW["nodes"]}

@activity.defn
async def run_node(payload: dict) -> dict:
    """节点 = 我们的 RUNTIME 里的一次真执行（会话 → 交付件 → 独立判据）。"""
    node, run_dir, brief = payload["node"], payload["run_dir"], payload["brief_file"]
    cmd = [sys.executable, os.path.join(ROOT, "tools/flow-sim/runtime-exec.py"),
           "--node", node, "--run-dir", run_dir, "--brief-file", brief,
           "--timeout", "900", "--provider", payload.get("provider", "ollama"),
           "--model", payload.get("model", "qwen3.8:27b-64k")]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=1000, cwd=ROOT)
    last = [l for l in p.stdout.strip().split("\n") if l.startswith("{")]
    row = json.loads(last[-1]) if last else {"verdict": "error", "stderr": p.stderr[-300:]}
    row["rc"] = p.returncode
    return row

@workflow.defn
class RtFlow:
    def __init__(self): self.events = []; self.visits = {}

    @workflow.query
    def trace(self): return {"events": self.events}

    def ev(self, **kw):
        kw["seq"] = len(self.events) + 1; self.events.append(kw)

    @workflow.run
    async def run(self, params: dict) -> dict:
        cur, guard = params["start"], 0
        while cur != "DONE" and guard < 50:
            guard += 1
            n = NODES[cur]; self.visits[cur] = self.visits.get(cur, 0) + 1
            brief = (params.get("briefs") or {}).get(cur)
            self.ev(type="NODE_START", node=cur, visit=self.visits[cur])
            r = await workflow.execute_activity(run_node, {"node": cur, "run_dir": params["run_dir"],
                                                           "brief_file": brief,
                                                           "provider": params.get("provider"),
                                                           "model": params.get("model")},
                                                start_to_close_timeout=timedelta(seconds=1200))
                                                # 注意：不设 heartbeat_timeout —— 适配器在子进程里阻塞，
                                                # 不会发 heartbeat，设了就会在 120s 后判超时并**重派一次**（实测风险）。
            self.ev(type="NODE_END" if r.get("verdict") == "pass" else "BLOCKED",
                    node=cur, visit=self.visits[cur], verdict=r.get("verdict"), rc=r.get("rc"),
                    session=r.get("session_id"), deliverable=r.get("deliverable"),
                    bytes=r.get("bytes"), judge_rc=r.get("judge_rc"), elapsed=r.get("elapsed_sec"),
                    reason=r.get("turn_end_reason"))
            if r.get("verdict") == "pass":
                cur = (n.get("on_pass") or {}).get("to") or "DONE"
            else:
                cur = next((f.get("to") for f in (n.get("on_fail") or [])), "DONE")
        self.ev(type="INSTANCE_END", verdict="done")
        return {"events": self.events}

async def main():
    cfg = json.load(open(sys.argv[1], encoding="utf-8"))
    c = await Client.connect("localhost:7234")
    wid = "WF-RT-" + str(int(__import__("time").time()))
    async with Worker(c, task_queue="rtflow", workflows=[RtFlow], activities=[run_node]):
        h = await c.start_workflow(RtFlow.run, cfg, id=wid, task_queue="rtflow")
        r = await h.result()
    print(json.dumps({"workflow_id": wid, "events": r["events"]}, ensure_ascii=False, indent=1))

if __name__ == "__main__":
    asyncio.run(main())
