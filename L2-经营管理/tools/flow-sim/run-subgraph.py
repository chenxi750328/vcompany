#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run-subgraph.py — 真跑一次子图实例（参数校验 → 逐节点真执行 → 出参回填）

子图不是"图上一个节点"：它有独立入参/出参、自己的节点与返工边。
本工具证明的是：主图实例化子图时带参数进去、子图跑完把结论交回主图。
"""
import argparse, json, os, re, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FLOW = json.load(open(os.path.join(ROOT, "data/workflow/step0-ft.flow.v2.json"), encoding="utf-8"))
SG = {s["id"]: s for s in FLOW["subgraphs"]}

def check_params(sg, params):
    """入参必须按声明校验：少传、类型不符、枚举越界都要当场拒，不能带病进子图。"""
    spec, bad = sg.get("params_in") or {}, []
    for k, t in spec.items():
        if k not in params: bad.append(f"缺 {k}（声明 {t}）"); continue
        v = params[k]
        if t == "string" and not isinstance(v, str): bad.append(f"{k} 应为 string，给的是 {type(v).__name__}")
        elif t == "bool" and not isinstance(v, bool): bad.append(f"{k} 应为 bool")
        elif t == "list" and not isinstance(v, list): bad.append(f"{k} 应为 list")
        elif t.startswith("enum:"):
            allow = t.split(":", 1)[1].split("|")
            if v not in allow: bad.append(f"{k}={v!r} 不在 {allow}")
        elif t == "iso8601":
            if not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", str(v)): bad.append(f"{k} 不是 ISO8601：{v!r}")
    return bad

def run_node(node, run_dir, brief_dir, provider, model, timeout, params, backend="dsh"):
    brief = open(os.path.join(brief_dir, f"{node}.txt"), encoding="utf-8").read()
    brief += "\n\n【实例参数】\n" + json.dumps(params, ensure_ascii=False, indent=1)
    bf = os.path.join(run_dir, f"brief-{node}.txt"); open(bf, "w", encoding="utf-8").write(brief)
    cmd = [sys.executable, os.path.join(ROOT, "tools/flow-sim/runtime-exec.py"),
           "--node", node, "--run-dir", run_dir, "--brief-file", bf,
           "--timeout", str(timeout), "--provider", provider, "--model", model,
               "--backend", backend]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 300, cwd=ROOT)
    last = [l for l in p.stdout.strip().split("\n") if l.startswith("{")]
    return json.loads(last[-1]) if last else {"verdict": "error", "stderr": p.stderr[-300:]}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--subgraph", required=True); ap.add_argument("--params", required=True)
    ap.add_argument("--run-dir", required=True); ap.add_argument("--brief-dir", default="/tmp/step0briefs")
    ap.add_argument("--provider", default="ollama"); ap.add_argument("--model", default="qwen3.8:27b-64k")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--validate-only", action="store_true", help="只校验入参，不跑节点")
    ap.add_argument("--backend", default="dsh", choices=["dsh", "lane"])
    a = ap.parse_args()

    sg = SG[a.subgraph]; params = json.loads(a.params)
    bad = check_params(sg, params)
    print(json.dumps({"subgraph": a.subgraph, "params_in": params, "param_check": bad or "ok"}, ensure_ascii=False))
    if bad:
        print(json.dumps({"refused": True, "why": bad}, ensure_ascii=False)); sys.exit(2)

    os.makedirs(a.run_dir, exist_ok=True)
    nodes = {n["id"]: n for n in sg["nodes"]}
    nxt = {e["from"]: e["to"] for e in sg["edges"] if not e.get("on")}
    cur, visits, events = sg["nodes"][0]["id"], {}, []
    while cur:
        visits[cur] = visits.get(cur, 0) + 1
        if visits[cur] > 2:
            events.append({"type": "ESCALATE", "node": cur}); break
        t0 = time.time()
        row = run_node(cur, a.run_dir, a.brief_dir, a.provider, a.model, a.timeout, params, a.backend)
        ev = {"node": cur, "name": nodes[cur]["name"], "verdict": row.get("verdict"),
              "elapsed": round(time.time() - t0, 1), "session": row.get("session_id"),
              "bytes": row.get("bytes"), "params_carried": True}
        events.append(ev); print(json.dumps(ev, ensure_ascii=False), flush=True)
        if row.get("verdict") != "pass":
            events.append({"type": "BLOCKED", "node": cur}); break
        cur = nxt.get(cur)

    out = {}
    if cur is None or events[-1].get("type") != "ESCALATE":
        # 出参回填：按声明从子图产物里取
        for k, t in (sg.get("params_out") or {}).items():
            out[k] = None
        vp = os.path.join(a.run_dir, "C3", "verdict.json")
        if os.path.exists(vp):
            v = json.load(open(vp, encoding="utf-8"))
            out.update({"verdict": v.get("verdict"), "minuted": v.get("minuted"),
                        "ruling_ref": v.get("ruling_ref")})
    res = {"subgraph": a.subgraph, "events": events, "params_out": out,
           "ended_ok": events[-1].get("type") not in ("ESCALATE", "BLOCKED")}
    print(json.dumps(res, ensure_ascii=False, indent=1))
    json.dump(res, open(os.path.join(a.run_dir, "subgraph.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

if __name__ == "__main__":
    main()
