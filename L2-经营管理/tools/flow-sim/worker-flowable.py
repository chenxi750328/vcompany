#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""worker-flowable.py — Flowable 侧的执行器（claim → 跑 RUNTIME → complete 回填 verdict）

Flowable 的好处：任务有 createTime / claimTime，能算出「引擎派单 → 我们真正开工」的时延。
"""
import json, os, subprocess, sys, time, urllib.request, base64

BASE = "http://localhost:8089/flowable-rest/service"
AUTH = "Basic " + base64.b64encode(b"rest-admin:test").decode()
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def api(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": AUTH, "Content-Type": "application/json", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read().decode()
    return json.loads(raw) if raw.strip() else {}

def main():
    cfg = json.load(open(sys.argv[1], encoding="utf-8"))
    node, run_dir, brief = cfg["node"], cfg["run_dir"], cfg["brief"]

    inst = api("POST", "/runtime/process-instances", {"processDefinitionKey": "nodeFlow", "businessKey": cfg.get("bk", "STEP0-" + node)})
    pid = inst["id"]
    print(f"[flowable] 实例 {pid} 已起，停在节点 {node}")

    tasks = api("GET", f"/runtime/tasks?processInstanceId={pid}")["data"]
    if not tasks:
        print("[flowable] 没拿到任务（图没走到该节点？）"); sys.exit(3)
    t = tasks[0]
    create_time = t.get("createTime")
    print(f"[flowable] 认到任务 {t['id']}  createTime={create_time}")

    t_claim = time.time()
    api("POST", f"/runtime/tasks/{t['id']}", {"action": "claim", "assignee": "cx-worker"})
    print(f"[flowable] 已 claim（签收）")

    cmd = [sys.executable, os.path.join(ROOT, "tools/flow-sim/runtime-exec.py"),
           "--node", node, "--run-dir", run_dir, "--brief-file", brief,
           "--timeout", "900", "--provider", cfg.get("provider", "ollama"),
           "--model", cfg.get("model", "qwen3.8:27b-64k")]
    if cfg.get("no_judge"): cmd.append("--no-judge")
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=1000, cwd=ROOT)
    last = [l for l in p.stdout.strip().split("\n") if l.startswith("{")]
    row = json.loads(last[-1]) if last else {"verdict": "error"}
    verdict = row.get("verdict", "error")

    api("POST", f"/runtime/tasks/{t['id']}", {"action": "complete", "variables": [
        {"name": "verdict", "value": verdict},
        {"name": "session_id", "value": row.get("session_id")},
        {"name": "elapsed_sec", "value": row.get("elapsed_sec")},
    ]})
    try:
        inst2 = api("GET", f"/runtime/process-instances/{pid}")
    except Exception:
        # 已结束的实例不在 runtime 库，只能查 history（404 是正常现象，不是失败）
        inst2 = api("GET", f"/history/historic-process-instances/{pid}")
    print(json.dumps({"process_instance": pid, "task": t["id"], "create_time": create_time,
                      "claim_to_complete_sec": round(time.time() - t_claim, 1),
                      "verdict": verdict, "session": row.get("session_id"),
                      "elapsed_sec": row.get("elapsed_sec"),
                      "ended": inst2.get("ended"), "ended_to_activity": inst2.get("activityId")},
                     ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()
