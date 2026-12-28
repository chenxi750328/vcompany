"""flow_def v2 → Temporal 解释器：读 JSON 跑图，产出**事件轨迹**（不是只产出"完成"）。"""
import asyncio, json
from datetime import timedelta
from temporalio import workflow, activity
from temporalio.client import Client

import os
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SIM = os.environ.get("FLOW_SIM_DIR", os.path.join(ROOT, "data/workflow/sim"))
FLOW = json.load(open(os.path.join(ROOT, "data/workflow/step0-ft.flow.v2.json"), encoding='utf-8'))
NODES = {n["id"]: n for n in FLOW["nodes"]}
LOOPS = {(l["from"], l["to"]): l for l in FLOW["loops"]}
SUBGRAPHS = {s["id"]: s for s in FLOW["subgraphs"]}
CODES = {c["code"]: c for c in FLOW["exception_codes"]}

DEFS = json.load(open(os.path.join(SIM, 'node_defs.json'), encoding='utf-8'))

def _render(node, defect):
    d = DEFS[node]
    body = d["base"]
    if defect and defect in d.get("defect_map", {}):
        rule = d["defect_map"][defect]
        if "remove" in rule: body = body.replace(rule["remove"], "")
        if "replace" in rule:
            for a, b in rule["replace"].items(): body = body.replace(a, b)
    return body

def _check(node, body):
    """机械验收：只看交付件内容，不看谁写的。返回 (ok, failed_ids)"""
    failed = []
    for c in DEFS[node]["checks"]:
        for needle in c.get("must_contain", []):
            if needle not in body: failed.append(c["id"]); break
    return (not failed), failed

def _task_row(node, visit, body, ok, failed, run_id):
    import time, os
    row = {"task_id": f"SIM-{node}-{run_id.split('-')[-1]}-{visit}", "flow_id": FLOW["flow_id"],
           "node": node, "stage": DEFS[node]["stage"], "owner_role": DEFS[node]["owner_role"],
           "run_id": run_id, "visit": visit,
           "deliverable_path": os.path.join(SIM, "deliv", f"{node}-{run_id.split('-')[-1]}-{visit}", DEFS[node]["deliverable"]),
           "status": "done" if ok else "failed", "cases_checked": [{"id": c["id"], "ok": True} for c in DEFS[node]["checks"]],
           "checks_failed": failed, "verified_by_ag": None, "verified_at": None,
           "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
    return row

@activity.defn
async def exec_node(payload: dict) -> dict:
    """节点 = 真实 TASK：产出交付件 → 机械验收 → 落 TASK 行 → 结论由交付件决定。"""
    import os, json as _j, asyncio as _a
    await _a.sleep(0.02)
    node, visit, run_id = payload["node"], payload["visit"], payload.get("run_id", "run-0")
    defects = (payload.get("defects") or {}).get(node) or []
    defect = defects[visit - 1] if visit - 1 < len(defects) else ""
    body = _render(node, defect)
    ok, failed = _check(node, body)
    row = _task_row(node, visit, body, ok, failed, run_id)
    os.makedirs(os.path.dirname(row["deliverable_path"]), exist_ok=True)
    open(row["deliverable_path"], "w", encoding="utf-8").write(body)
    with open(os.path.join(SIM, "tasks", "run-" + run_id.split("-")[-1] + ".jsonl"), "a", encoding="utf-8") as f:
        f.write(_j.dumps(row, ensure_ascii=False) + "\n")
    return {"task_id": row["task_id"], "deliverable": row["deliverable_path"],
            "rc": 0 if ok else 1, "checks_failed": failed, "outcome": "pass" if ok else "fail",
            "code": "" if ok else DEFS[node]["code_on_fail"]}

@activity.defn
async def exec_subgraph(payload: dict) -> dict:
    await asyncio.sleep(0.02)
    return {k: (f"<{k}>" if t.startswith("string") else (True if t == "bool" else
            ("approve" if t.startswith("enum:") else [])))
            for k, t in payload["params_out"].items()}

@workflow.defn
class FlowRun:
    def __init__(self):
        self.events = []; self.visits = {}; self.looops = {}; self.pending = {}

    @workflow.signal
    def decide(self, d: dict): self.pending["decision"] = d

    @workflow.query
    def trace(self): return {"events": self.events}

    def ev(self, **kw):
        kw["seq"] = len(self.events) + 1
        self.events.append(kw)

    @workflow.run
    async def run(self, params: dict) -> dict:
        defects = params.get("defects", {})
        cur = "N1"; guard = 0
        while cur and cur != "DONE" and guard < 200:
            guard += 1
            n = NODES[cur]; self.visits[cur] = self.visits.get(cur, 0) + 1
            self.ev(type="NODE_START", node=cur, stage=n["stage"], visit=self.visits[cur])
            r = await workflow.execute_activity(exec_node, {"node": cur, "visit": self.visits[cur],
                                                "defects": params.get("defects", {}),
                                                "run_id": workflow.info().workflow_id},
                                        start_to_close_timeout=timedelta(seconds=30))
            if r["outcome"] == "pass":
                self.ev(type="NODE_END", node=cur, visit=self.visits[cur], result="pass",
                        task_id=r["task_id"], deliverable=r["deliverable"], rc=r["rc"])
                cur = (n.get("on_pass") or {}).get("to") or "DONE"
                continue
            # 失败：一次失败只产生一种处置（子图 / 循环 / 升级），由 clear_by 决定
            code = r["code"]
            self.ev(type="BLOCKED", node=cur, visit=self.visits[cur], code=code,
                    task_id=r["task_id"], deliverable=r["deliverable"], rc=r["rc"],
                    checks_failed=r["checks_failed"])
            tgt = next((f.get("to") for f in (n.get("on_fail") or [])), None)
            ec = CODES.get(code) or {}
            disp = ec.get("clear_by")
            sg_id = ec.get("escalate_to")
            if disp == "subgraph" and sg_id in SUBGRAPHS:
                sg = SUBGRAPHS[sg_id]
                pin = {k: (params.get("sub_params", {}).get(k) or f"<{k}>") for k in sg["params_in"]}
                self.ev(type="SUBGRAPH_START", node=cur, subgraph=sg_id, params_in=pin)
                pout = await workflow.execute_activity(exec_subgraph, {"params_out": sg["params_out"]},
                                                       start_to_close_timeout=timedelta(seconds=30))
                self.ev(type="SUBGRAPH_END", node=cur, subgraph=sg_id, params_out=pout)
                cur = tgt
                continue
            lp = LOOPS.get((cur, tgt)) or LOOPS.get((cur, cur))
            if disp in ("rework", "retry") and lp:
                lid = lp["id"]; self.looops[lid] = self.looops.get(lid, 0) + 1
                cnt = self.looops[lid]
                if cnt <= lp["max"]:
                    self.ev(type="LOOP", node=cur, loop_id=lid, count=cnt, max=lp["max"])
                    cur = tgt
                    continue
                at = lp["on_exhaust"].get("at") or cur
                self.ev(type="ESCALATE", node=at, loop_id=lid, attempts=cnt, max=lp["max"],
                        code=lp["on_exhaust"]["escalate"])
                self.ev(type="BLOCKED", node=at, code=lp["on_exhaust"]["escalate"], wait_started=True)
                await workflow.wait_condition(lambda: "decision" in self.pending)
                self.ev(type="DECIDED", node=at, by=self.pending["decision"].get("by"),
                        ok=self.pending["decision"].get("ok"))
                if not self.pending["decision"].get("ok"):
                    self.ev(type="INSTANCE_END", verdict="rejected"); return {"events": self.events}
                cur = tgt
                continue
            # 其余（decision 类，含 SPEC_CONFLICT / PRESIDENT_DECISION）直接升级等人
            self.ev(type="ESCALATE", node=cur, code=code)
            self.ev(type="BLOCKED", node=cur, code="PRESIDENT_DECISION", wait_started=True)
            await workflow.wait_condition(lambda: "decision" in self.pending)
            self.ev(type="DECIDED", node=cur, by=self.pending["decision"].get("by"),
                    ok=self.pending["decision"].get("ok"))
            if not self.pending["decision"].get("ok"):
                self.ev(type="INSTANCE_END", verdict="rejected"); return {"events": self.events}
            cur = tgt
        self.ev(type="INSTANCE_END", verdict="done")
        return {"events": self.events}

async def main():
    import sys
    scen = json.load(open(sys.argv[1], encoding='utf-8')) if len(sys.argv) > 1 else {}
    out = sys.argv[2] if len(sys.argv) > 2 else "/tmp/step0demo/trace.json"
    c = await Client.connect("localhost:7234")
    from temporalio.worker import Worker
    wid = "WF-FLOWDEF-" + str(int(__import__("time").time()*1000))
    async with Worker(c, task_queue="flowdef", workflows=[FlowRun], activities=[exec_node, exec_subgraph]):
        h = await c.start_workflow(FlowRun.run, {"defects": scen.get("defects", {}),
                                                 "sub_params": scen.get("sub_params", {})},
                                   id=wid, task_queue="flowdef")
        done = asyncio.ensure_future(h.result())
        while True:
            await asyncio.sleep(0.05)
            if done.done(): break
            # 需要裁决时喂信号
            try:
                st = await h.query(FlowRun.trace)
                if any(e["type"] == "BLOCKED" and e.get("wait_started") for e in st["events"]):
                    await h.signal(FlowRun.decide, {"ok": True, "by": "president"})
            except Exception:
                pass
        r = await done
    json.dump({"workflow_id": wid, "events": r["events"]}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("instances:", wid, "events:", len(r["events"]), "->", out)
if __name__ == "__main__":
    asyncio.run(main())
