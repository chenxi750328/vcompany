#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wf.py — WORKFLOW 实例的上层接口（Temporal 驱动器）

三条命令，语义就是总裁用例里的「启动实例运行 / 查进度 / 看日志」：

  wf.py start  --id <实例ID> --flow-def data/workflow/x.flow.json --run-dir <dir> --brief-dir <dir>
         → 启动一次 WORKFLOW 实例（同一 --id 重复 start 是幂等：已存在直接返回状态，不重开）
  wf.py status --id <实例ID>
         → {state, cursor, trail}：workflow 侧 query 的结果（引擎真值）
  wf.py log    --id <实例ID>
         → 投影出来的 chain.json 事件（看板读同一份）
  wf.py decide --id <实例ID> --approve|--reject
         → 对 ESCALATE 的实例下人工决定（signal）
  wf.py doctor
         → 引擎/worker/队列 四项体检，rc=0 全绿

依赖：temporalio（仓库内 venv：tools/flow-sim/venv-temporal）
退出码：0 成功｜2 参数错｜3 引擎不可用｜4 实例不存在
"""
import argparse
import asyncio
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools/flow-sim"))

# ── venv 自举（块 C①）────────────────────────────────────────────────────
# temporalio 只装在 tools/flow-sim/venv-temporal；系统 python3 直接调会
# `ModuleNotFoundError: No module named 'temporalio'` —— 看起来像"引擎坏了"，
# 实际只是解释器不对。这里自举重入 venv；venv 真缺就报结构化 E_VENV_MISSING(rc=3)。
def _bootstrap():
    if os.environ.get("WF_NO_BOOTSTRAP") == "1":
        return
    try:
        import temporalio  # noqa: F401
        return
    except ImportError:
        pass
    venv = os.environ.get("WF_VENV_PY") or os.path.join(
        ROOT, "tools/flow-sim/venv-temporal/bin/python")
    if not os.path.exists(venv):
        print(json.dumps({"ok": False, "rc": 3, "code": "E_VENV_MISSING", "venv": venv,
                          "message": "需要 temporalio：venv 不存在；先建 venv 或设 WF_VENV_PY"},
                         ensure_ascii=False))
        sys.exit(3)
    os.execv(venv, [venv, os.path.abspath(__file__)] + sys.argv[1:])


_bootstrap()

ADDR = os.environ.get("WF_ADDRESS") or "localhost:7234"
TASK_QUEUE = os.environ.get("WF_TASK_QUEUE") or "step0"
PREFIX = os.environ.get("WF_ID_PREFIX") or "wf"


def wf_id(instance_id):
    return "%s-%s" % (PREFIX, instance_id)


async def _client():
    from temporalio.client import Client
    return await Client.connect(ADDR)


async def cmd_start(a):
    from wf_worker import Step0Flow  # noqa
    c = await _client()
    # 绝对路径在客户端算好：workflow 里不许碰 os.path（Temporal 沙箱限制）
    spec = {"instance_id": a.id, "flow_def": a.flow_def, "run_dir": a.run_dir,
            "run_dir_abs": os.path.join(ROOT, a.run_dir),
            "brief_dir_abs": os.path.abspath(a.brief_dir),
            "provider": a.provider, "model": a.model, "backend": a.backend,
            "timeout": a.timeout, "start": a.start or ""}
    try:
        h = await c.start_workflow(Step0Flow.run, spec, id=wf_id(a.id), task_queue=TASK_QUEUE)
        # 可复现性：实例当初是用哪版引擎、哪份流程定义跑的（防止"旧代码结论混用"）
        import hashlib
        try:
            _b = open(os.path.join(ROOT, a.flow_def), "rb").read()
            spec_sha = hashlib.sha256(_b).hexdigest()[:16]
        except OSError:
            spec_sha = ""
        try:
            import temporalio
            eng = "temporalio-%s" % getattr(temporalio, "__version__", "?")
        except ImportError:
            eng = "?"
        print(json.dumps({"ok": True, "instance": a.id, "workflow_id": h.id, "started": True,
                          "engine_version": eng, "flow_sha256": spec_sha}, ensure_ascii=False))
        return 0
    except Exception as e:
        # 已存在 ⇒ 幂等返回（WorkflowExecutionAlreadyStarted）
        if "already started" in str(e).lower() or "AlreadyStarted" in type(e).__name__:
            print(json.dumps({"ok": True, "instance": a.id, "started": False, "code": "E_ALREADY_STARTED"},
                             ensure_ascii=False))
            return 0
        print(json.dumps({"ok": False, "rc": 3, "error": str(e)[:300]}, ensure_ascii=False))
        return 3


async def cmd_status(a):
    c = await _client()
    try:
        h = c.get_workflow_handle(wf_id(a.id))
        st = await h.query("status")
        desc = await h.describe()
        print(json.dumps({"ok": True, "instance": a.id, "workflow_id": h.id,
                          "state": desc.status.name if hasattr(desc.status, "name") else str(desc.status),
                          "status": st}, ensure_ascii=False))
        return 0
    except Exception as e:
        code = 4 if "not found" in str(e).lower() else 3
        print(json.dumps({"ok": False, "rc": code, "error": str(e)[:300]}, ensure_ascii=False))
        return code


def cmd_log(a):
    """chain.json 是投影（看板与审计读同一份）。"""
    p = os.path.join(ROOT, a.run_dir, "chain.json") if a.run_dir else None
    if not p:
        print(json.dumps({"ok": False, "rc": 2, "error": "需要 --run-dir"}, ensure_ascii=False))
        return 2
    if not os.path.exists(p):
        print(json.dumps({"ok": False, "rc": 4, "error": "chain.json 不存在：%s" % p}, ensure_ascii=False))
        return 4
    ev = json.load(open(p, encoding="utf-8"))
    if a.tail:
        ev = ev[-a.tail:]
    for e in ev:
        print("%-14s %-4s %-9s %s" % (e.get("ts", ""), e.get("node") or "", e.get("type", ""),
                                      e.get("verdict") or e.get("final") or ""))
    return 0


async def cmd_decide(a):
    c = await _client()
    h = c.get_workflow_handle(wf_id(a.id))
    await h.signal("human_decision", bool(a.approve))
    print(json.dumps({"ok": True, "instance": a.id, "approved": bool(a.approve)}, ensure_ascii=False))
    return 0


async def cmd_list(a):
    """列出 Step0Flow 实例（真源 = Temporal，不接受本地自报）。"""
    from temporalio.client import Client
    c = await Client.connect(ADDR)
    rows = []
    async for w in c.list_workflows("WorkflowType='Step0Flow'"):
        st = w.status.name if getattr(w, "status", None) else "UNKNOWN"
        stime = w.start_time.timestamp() if getattr(w, "start_time", None) else 0
        rows.append({"id": w.id, "status": st, "start_time": stime,
                     "age_min": round((__import__("time").time() - stime) / 60, 1) if stime else None})
    if a.stale:
        rows = [r for r in rows if r["status"] == "RUNNING"
                and (r["age_min"] is None or r["age_min"] >= a.older_than)]
    rows.sort(key=lambda r: -(r["start_time"] or 0))
    if a.json:
        print(json.dumps({"ok": True, "count": len(rows), "older_than_min": a.older_than,
                          "workflows": rows}, ensure_ascii=False))
    else:
        for r in rows:
            print("%-34s %-12s %s min" % (r["id"], r["status"], r["age_min"]))
        print("共 %d 个%s" % (len(rows), "（stale）" if a.stale else ""))
    return 0


async def cmd_terminate(a):
    """停掉一个实例：残留实例的唯一合法出口（没有这个命令就只能手敲 temporal CLI）。"""
    from temporalio.client import Client
    c = await Client.connect(ADDR)
    h = c.get_workflow_handle(wf_id(a.id) if not a.id.startswith(PREFIX + "-") else a.id)
    try:
        await h.terminate(reason=a.reason or "wf.py terminate")
    except Exception as e:
        print(json.dumps({"ok": False, "rc": 4, "code": "E_TERMINATE_FAILED",
                          "error": "%s: %s" % (type(e).__name__, str(e)[:200])}, ensure_ascii=False))
        return 4
    # 理由留档（append-only，便于事后追"谁停的、为什么"）
    try:
        p2 = os.path.join(ROOT, "data/workflow/terminations.jsonl")
        os.makedirs(os.path.dirname(p2), exist_ok=True)
        with open(p2, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": __import__("time").strftime("%Y-%m-%dT%H:%M:%S+08:00"),
                                "workflow_id": h.id, "reason": a.reason or "",
                                "by": a.by}, ensure_ascii=False) + "\n")
    except OSError:
        pass
    out = {"ok": True, "instance": a.id, "workflow_id": h.id, "status": "TERMINATED",
           "reason": a.reason or "", "by": a.by}
    print(json.dumps(out, ensure_ascii=False))
    return 0


async def cmd_reset(a):
    """复位到指定事件点（SDK 无 reset；走 temporal CLI，缺 CLI 就明确不支持）。"""
    import shutil
    import subprocess
    cli = shutil.which("temporal") or os.path.expanduser("~/.temporalio/bin/temporal")
    if not os.path.exists(cli):
        print(json.dumps({"ok": False, "rc": 4, "code": "E_RESET_UNSUPPORTED",
                          "message": "reset 需要 temporal CLI（SDK 无此能力）"}, ensure_ascii=False))
        return 4
    argv = [cli, "workflow", "reset", "--address", ADDR,
            "--workflow-id", wf_id(a.id), "--reason", a.reason or "wf.py reset"]
    if a.event_id:
        argv += ["--event-id", str(a.event_id)]
    else:
        argv += ["--reset-points", "FirstWorkflowTask"]
    p3 = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    ok = p3.returncode == 0
    print(json.dumps({"ok": ok, "rc": 0 if ok else 4,
                      "code": "OK" if ok else "E_RESET_FAILED",
                      "out": ((p3.stdout or "") + (p3.stderr or ""))[-300:]}, ensure_ascii=False))
    return 0 if ok else 4


async def cmd_doctor(a):
    out = {"ok": True, "checks": []}
    try:
        c = await _client()
        out["checks"].append({"name": "engine", "ok": True, "detail": ADDR})
    except Exception as e:
        out["ok"] = False
        out["checks"].append({"name": "engine", "ok": False, "detail": str(e)[:120]})
        print(json.dumps(out, ensure_ascii=False))
        return 3
    for name in ("wf_worker", "node_runner"):
        try:
            __import__(name)
            out["checks"].append({"name": name, "ok": True, "detail": "import ok"})
        except Exception as e:
            out["ok"] = False
            out["checks"].append({"name": name, "ok": False, "detail": str(e)[:120]})
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 3


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("start"); s.add_argument("--id", required=True)
    s.add_argument("--flow-def", required=True); s.add_argument("--run-dir", required=True)
    s.add_argument("--brief-dir", required=True); s.add_argument("--provider", default="ollama")
    s.add_argument("--model", default="qwen3.8:27b-32k"); s.add_argument("--backend", default="dsh")
    s.add_argument("--timeout", type=int, default=600); s.add_argument("--start", default="")

    s = sub.add_parser("status"); s.add_argument("--id", required=True)

    s = sub.add_parser("log"); s.add_argument("--run-dir", default="")
    s.add_argument("--tail", type=int, default=0)

    s = sub.add_parser("decide"); s.add_argument("--id", required=True)
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--approve", dest="approve", action="store_true")
    g.add_argument("--reject", dest="approve", action="store_false")

    s = sub.add_parser("list"); s.add_argument("--json", action="store_true")
    s.add_argument("--stale", action="store_true", help="只列 RUNNING 且超过 --older-than 分钟的")
    s.add_argument("--older-than", type=int, default=60, dest="older_than")

    s = sub.add_parser("terminate"); s.add_argument("--id", required=True)
    s.add_argument("--reason", default=""); s.add_argument("--by", default="chenxiaojiu/DP")

    s = sub.add_parser("reset"); s.add_argument("--id", required=True)
    s.add_argument("--event-id", type=int, default=0, dest="event_id")
    s.add_argument("--reason", default="")

    sub.add_parser("doctor")
    a = ap.parse_args()

    fn = {"start": cmd_start, "status": cmd_status, "log": cmd_log,
          "decide": cmd_decide, "doctor": cmd_doctor,
          "list": cmd_list, "terminate": cmd_terminate, "reset": cmd_reset}[a.cmd]
    if a.cmd == "log":
        return fn(a)
    return asyncio.run(fn(a))


if __name__ == "__main__":
    sys.exit(main())
