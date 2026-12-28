#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""conc-flowable.py — Flowable 并行网关实测：两个分支同时派任务，我们并发 claim 并执行

判据：两个任务的 [claim, complete] 区间必须重叠；且引擎侧能看到两条并行执行。
"""
import base64, json, os, subprocess, sys, threading, time, urllib.request

BASE = "http://localhost:8089/flowable-rest/service"
AUTH = "Basic " + base64.b64encode(b"rest-admin:test").decode()
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BPMN = "/tmp/step0demo/parallel.bpmn20.xml"

def api(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": AUTH, "Content-Type": "application/json",
                                          "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read().decode()
    return json.loads(raw) if raw.strip() else {}

def run_node(tag, run_dir):
    brief = os.path.join("/tmp/step0briefs", f"{tag}.txt")
    cmd = [sys.executable, os.path.join(ROOT, "tools/flow-sim/runtime-exec.py"),
           "--node", tag, "--run-dir", os.path.join(run_dir, tag), "--brief-file", brief,
           "--timeout", "900", "--no-judge", "--provider", "ollama", "--model", "qwen3.8:27b-64k"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=1000, cwd=ROOT)
    last = [l for l in p.stdout.strip().split("\n") if l.startswith("{")]
    return json.loads(last[-1]) if last else {"verdict": "error"}

def main():
    run_dir = sys.argv[1]; os.makedirs(run_dir, exist_ok=True)
    with open(BPMN, "w", encoding="utf-8") as f:
        f.write('''<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL" xmlns:flowable="http://flowable.org/bpmn"
             targetNamespace="http://vcompany/step0">
  <process id="parFlow" name="parFlow" isExecutable="true">
    <startEvent id="s"/><sequenceFlow sourceRef="s" targetRef="gwSplit"/>
    <parallelGateway id="gwSplit"/>
    <sequenceFlow sourceRef="gwSplit" targetRef="tN7"/><sequenceFlow sourceRef="gwSplit" targetRef="tN8"/>
    <userTask id="tN7" name="N7 上库"/><userTask id="tN8" name="N8 QA"/>
    <sequenceFlow sourceRef="tN7" targetRef="gwJoin"/><sequenceFlow sourceRef="tN8" targetRef="gwJoin"/>
    <parallelGateway id="gwJoin"/><sequenceFlow sourceRef="gwJoin" targetRef="e"/><endEvent id="e"/>
  </process>
</definitions>''')
    # 部署 + 起实例
    import urllib.request as U
    bnd = "----x" + str(int(time.time()))
    body = (f"--{bnd}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"parallel.bpmn20.xml\"\r\n"
            f"Content-Type: text/xml\r\n\r\n").encode() + open(BPMN, "rb").read() + f"\r\n--{bnd}--\r\n".encode()
    req = U.Request(BASE + "/repository/deployments", data=body, method="POST",
                    headers={"Authorization": AUTH, "Content-Type": f"multipart/form-data; boundary={bnd}"})
    U.urlopen(req, timeout=60).read()
    inst = api("POST", "/runtime/process-instances", {"processDefinitionKey": "parFlow"})
    pid = inst["id"]

    tasks = api("GET", f"/runtime/tasks?processInstanceId={pid}")["data"]
    print(json.dumps({"process_instance": pid, "tasks": [{"id": t["id"], "key": t["taskDefinitionKey"],
                                                          "createTime": t.get("createTime")} for t in tasks]},
                     ensure_ascii=False))
    results, lock = {}, threading.Lock()

    def work(t):
        tag = "N7" if t["taskDefinitionKey"] == "tN7" else "N8"
        api("POST", f"/runtime/tasks/{t['id']}", {"action": "claim", "assignee": "cx-worker-" + tag})
        t0 = time.time()
        row = run_node(tag, run_dir)
        api("POST", f"/runtime/tasks/{t['id']}", {"action": "complete", "variables": [
            {"name": "verdict", "value": row.get("verdict")},
            {"name": "session_id", "value": row.get("session_id")}]})
        with lock:
            results[tag] = {"start": t0, "end": time.time(), "session": row.get("session_id"),
                            "verdict": row.get("verdict")}

    ths = [threading.Thread(target=work, args=(t,)) for t in tasks]
    wall0 = time.time()
    [t.start() for t in ths]; [t.join() for t in ths]
    wall = time.time() - wall0
    a, b = results.get("N7") or {}, results.get("N8") or {}
    ov = min(a.get("end", 0), b.get("end", 0)) - max(a.get("start", 0), b.get("start", 1))
    serial = (a.get("end", 0) - a.get("start", 0)) + (b.get("end", 0) - b.get("start", 0))
    print(json.dumps({"framework": "flowable", "parallel_gateway": ov > 0,
                      "overlap_sec": round(ov, 1), "wall_sec": round(wall, 1),
                      "serial_sec_estimate": round(serial, 1), "rows": results},
                     ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()
