#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""conc-langgraph.py — LangGraph 超步并行实测：同一超步内两个节点，是否真并发

判据：两个节点各自记录 [start, end]，两段必须时间重叠；且串行耗时 > 实测墙钟。
"""
import json, os, subprocess, sys, time
from typing import TypedDict
from langgraph.graph import StateGraph, START, END

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

class S(TypedDict, total=False):
    # ★ TypedDict 只保留声明过的键：第一版没声明 n7/n8，节点写了也被丢掉（结果 a/b 全空，
    #   我据此差点误判"没并发"——其实是判据自己没拿到数据）
    run_dir: str; a: dict; b: dict; n7: dict; n8: dict

def node(tag):
    def f(state: S) -> S:
        t0 = time.time()
        run_dir = os.path.join(state["run_dir"], tag)
        brief = os.path.join("/tmp/step0briefs", f"{tag}.txt")
        cmd = [sys.executable, os.path.join(ROOT, "tools/flow-sim/runtime-exec.py"),
               "--node", tag, "--run-dir", run_dir, "--brief-file", brief,
               "--timeout", "900", "--no-judge", "--provider", "ollama", "--model", "qwen3.8:27b-64k"]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=1000, cwd=ROOT)
        last = [l for l in p.stdout.strip().split("\n") if l.startswith("{")]
        row = json.loads(last[-1]) if last else {"verdict": "error"}
        return {tag.lower(): {"node": tag, "start": t0, "end": time.time(),
                              "session": row.get("session_id"), "verdict": row.get("verdict")}}
    return f

g = StateGraph(S)
g.add_node("N7", node("N7"))
g.add_node("N8", node("N8"))
# ★ 同一超步：两个节点都直接连 START，中间没有先后边
g.add_edge(START, "N7"); g.add_edge(START, "N8")
g.add_edge("N7", END);   g.add_edge("N8", END)
app = g.compile()

if __name__ == "__main__":
    rd = sys.argv[1]
    os.makedirs(rd, exist_ok=True)
    wall0 = time.time()
    out = app.invoke({"run_dir": rd})
    wall = time.time() - wall0
    a, b = out.get("n7") or {}, out.get("n8") or {}
    ov = min(a.get("end", 0), b.get("end", 0)) - max(a.get("start", 0), b.get("start", 1))
    serial = (a.get("end", 0) - a.get("start", 0)) + (b.get("end", 0) - b.get("start", 0))
    print(json.dumps({"framework": "langgraph", "superstep_parallel": ov > 0,
                      "overlap_sec": round(ov, 1), "wall_sec": round(wall, 1),
                      "serial_sec_estimate": round(serial, 1),
                      "a": {k: (round(v, 1) if isinstance(v, float) else v) for k, v in a.items()},
                      "b": {k: (round(v, 1) if isinstance(v, float) else v) for k, v in b.items()}},
                     ensure_ascii=False, indent=1))
