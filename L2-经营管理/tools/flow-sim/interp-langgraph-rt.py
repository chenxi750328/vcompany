#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""interp-langgraph-rt.py — 同一个 RUNTIME adapter 挂到 LangGraph 上（验证接口通用性）

关键点：adapter（runtime-exec.py）一字不改，只换"谁来调它"。
LangGraph 的节点函数是普通 python 函数（可 async），内部 subprocess 调 adapter 即可。
"""
import asyncio, json, os, subprocess, sys, time
from typing import TypedDict
from langgraph.graph import StateGraph, START, END

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

class S(TypedDict, total=False):
    node: str; run_dir: str; brief: str; verdict: str; row: dict; trace: list

def call_runtime(node, run_dir, brief, provider="ollama", model="qwen3.8:27b-64k", no_judge=True):
    cmd = [sys.executable, os.path.join(ROOT, "tools/flow-sim/runtime-exec.py"),
           "--node", node, "--run-dir", run_dir, "--brief-file", brief,
           "--timeout", "900", "--provider", provider, "--model", model]
    if no_judge: cmd.append("--no-judge")
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=1000, cwd=ROOT)
    last = [l for l in p.stdout.strip().split("\n") if l.startswith("{")]
    return json.loads(last[-1]) if last else {"verdict": "error", "stderr": p.stderr[-300:]}

def n_run(state: S) -> S:
    t0 = time.time()
    row = call_runtime(state["node"], state["run_dir"], state["brief"])
    ev = {"seq": len(state.get("trace") or []) + 1, "type": "NODE_END" if row.get("verdict") == "pass" else "BLOCKED",
          "node": state["node"], "verdict": row.get("verdict"), "session": row.get("session_id"),
          "bytes": row.get("bytes"), "elapsed": row.get("elapsed_sec")}
    return {"verdict": row.get("verdict"), "row": row, "trace": (state.get("trace") or []) + [ev]}

def route(state: S) -> str:
    return "ok" if state.get("verdict") == "pass" else "bad"

def n_done(state: S) -> S:
    return {"trace": (state.get("trace") or []) + [{"seq": len(state.get("trace") or []) + 1, "type": "INSTANCE_END"}]}

def build():
    g = StateGraph(S)
    g.add_node("N1", n_run)
    g.add_node("DONE", n_done)
    g.add_node("REWORK", n_done)
    g.add_edge(START, "N1")
    g.add_conditional_edges("N1", route, {"ok": "DONE", "bad": "REWORK"})
    g.add_edge("DONE", END); g.add_edge("REWORK", END)
    return g.compile()

if __name__ == "__main__":
    cfg = json.load(open(sys.argv[1], encoding="utf-8"))
    app = build()
    out = app.invoke({"node": cfg["node"], "run_dir": cfg["run_dir"], "brief": cfg["brief"], "trace": []})
    print(json.dumps({"framework": "langgraph", "verdict": out.get("verdict"),
                      "row": out.get("row"), "trace": out.get("trace")}, ensure_ascii=False, indent=1))
