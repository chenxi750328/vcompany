#!/usr/bin/env python3
"""M1 FlowRunner MVP — 0-token 读 flow JSON，按 dependsOn 推进 bridge 步骤。

用法:
  python3 scripts/flow_runner.py --flow tb-001-pilot [--once|--start]
  python3 scripts/flow_runner.py --list

与 Hermes DAG 对标：step=卡，dependsOn=link，tick=dispatcher（不调 LLM）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
FLOWS_DIR = VC / "data" / "flows"
RUNS_DIR = VC / "data" / "flow-runs"
TOOLS = VC / "tools" / "chenfangzhu"
PM_QUEUE = VC / "data" / ".pm-dispatch-queue.jsonl"

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
if str(VC / "scripts") not in sys.path:
    sys.path.insert(0, str(VC / "scripts"))


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def log(msg: str) -> None:
    ts = datetime.now().astimezone().strftime("%H:%M:%S")
    print(f"[{ts}] [flow-runner] {msg}", flush=True)


def save_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def flow_path(flow_id: str) -> Path:
    return FLOWS_DIR / f"{flow_id}.json"


def run_path(flow_id: str) -> Path:
    return RUNS_DIR / f"{flow_id}.json"


def bridge_root_for(member_id: str) -> Path:
    m = {
        "ag-chenfangsi": VC / "data/chenfangsi",
        "ag-chenfangzhu": VC / "data/chenfangzhu",
        "ag-gemini": VC / "data/chenfangwu",
    }
    return m[member_id]


def init_run(flow: dict) -> dict:
    steps = {}
    for s in flow.get("steps", []):
        steps[s["stepId"]] = {
            "stepId": s["stepId"],
            "status": "pending",
            "artifactOk": False,
            "taskId": None,
            "outboxPath": None,
            "startedAt": None,
            "finishedAt": None,
        }
    return {
        "flowId": flow["flowId"],
        "status": "running",
        "orchestrator": flow.get("orchestrator", "ag-main"),
        "createdAt": _now(),
        "updatedAt": _now(),
        "currentStep": None,
        "steps": steps,
        "history": [{"ts": _now(), "action": "init", "by": "flow_runner"}],
    }


def load_or_init_run(flow: dict) -> dict:
    rp = run_path(flow["flowId"])
    run = load_json(rp)
    if run and run.get("steps"):
        return run
    run = init_run(flow)
    save_json_atomic(rp, run)
    return run


def deps_satisfied(step: dict, run: dict) -> bool:
    for dep in step.get("dependsOn") or []:
        st = (run.get("steps") or {}).get(dep) or {}
        if st.get("status") != "green":
            return False
    return True


def verify_outbox(outbox: dict, acceptance: dict) -> bool:
    if acceptance.get("outboxStatus") and outbox.get("status") != acceptance["outboxStatus"]:
        return False
    min_chars = int(acceptance.get("minOutputChars") or 0)
    if min_chars and len(str(outbox.get("output") or "")) < min_chars:
        return False
    return True


def append_pm_queue(entry: dict) -> None:
    PM_QUEUE.parent.mkdir(parents=True, exist_ok=True)
    with PM_QUEUE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def dispatch_step(step: dict, flow: dict, run: dict) -> dict:
    from bridge_enqueue import enqueue_member  # noqa: E402

    disp = step.get("dispatch") or {}
    method = disp.get("method", "bridge")
    ts = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    task_id = f"flow-{flow['flowId']}-{step['stepId']}-{ts}"
    prompt = step.get("prompt", "")

    if method != "bridge":
        return {"ok": False, "error": f"MVP only supports bridge dispatch, got {method}"}

    member = disp.get("bridgeMember") or step.get("memberId")
    out = enqueue_member(
        member,
        prompt,
        task_id=task_id,
        task_type=disp.get("taskType", "routine"),
        created_by=flow.get("orchestrator", "ag-main"),
        extra={"flowId": flow["flowId"], "stepId": step["stepId"], "benchmarkId": step.get("benchmarkId")},
    )
    st = run["steps"][step["stepId"]]
    st["status"] = "running"
    st["taskId"] = out.get("taskId", task_id)
    st["startedAt"] = _now()
    run["currentStep"] = step["stepId"]
    run["updatedAt"] = _now()
    run.setdefault("history", []).append(
        {"ts": _now(), "action": "dispatch", "stepId": step["stepId"], "taskId": st["taskId"]}
    )
    append_pm_queue(
        {
            "ts": _now(),
            "action": "flow_dispatch",
            "flowId": flow["flowId"],
            "stepId": step["stepId"],
            "taskId": st["taskId"],
            "assignee": member,
        }
    )
    from pm_wake_store import write_pm_wake  # noqa: E402

    write_pm_wake(
        {
            "reason": "flow_dispatch",
            "action": "po_monitor",
            "flowId": flow["flowId"],
            "stepId": step["stepId"],
            "instruction": f"Flow {flow['flowId']} 已派 step {step['stepId']} → {member}，taskId={st['taskId']}",
        }
    )
    return {"ok": True, **out}


def poll_running_steps(flow: dict, run: dict) -> None:
    for step in flow.get("steps", []):
        sid = step["stepId"]
        st = run["steps"][sid]
        if st.get("status") != "running" or not st.get("taskId"):
            continue
        member = step.get("memberId") or (step.get("dispatch") or {}).get("bridgeMember")
        root = bridge_root_for(member)
        outbox = root / "outbox" / f"{st['taskId']}.json"
        if not outbox.is_file():
            continue
        ob = load_json(outbox)
        if not ob:
            continue
        acc = step.get("acceptance") or {}
        if verify_outbox(ob, acc):
            st["status"] = "green"
            st["artifactOk"] = True
            st["outboxPath"] = str(outbox.relative_to(VC))
            st["finishedAt"] = _now()
            run.setdefault("history", []).append({"ts": _now(), "action": "green", "stepId": sid})
        elif ob.get("status") == "error":
            st["status"] = "failed"
            st["artifactOk"] = False
            st["finishedAt"] = _now()
            run.setdefault("history", []).append({"ts": _now(), "action": "failed", "stepId": sid})


def next_pending_step(flow: dict, run: dict) -> dict | None:
    for step in sorted(flow.get("steps", []), key=lambda s: int(s.get("order", 0))):
        sid = step["stepId"]
        st = run["steps"][sid]
        if st.get("status") != "pending":
            continue
        if deps_satisfied(step, run):
            return step
    return None


def _gate_channel_health() -> dict | None:
    """flow 推进前检查团队通道；P0 失败则阻断并写入 issues 提示。"""
    script = VC / "scripts" / "team-channel-health.py"
    if not script.is_file():
        return None
    try:
        p = subprocess.run(
            [sys.executable, str(script), "--json"],
            cwd=str(VC),
            capture_output=True,
            text=True,
            timeout=120,
        )
        rep = json.loads(p.stdout or "{}")
    except (subprocess.TimeoutExpired, json.JSONDecodeError, OSError):
        return {"ok": False, "blocked": True, "reason": "health_check_error"}
    if rep.get("readyForFlow"):
        return None
    return {"ok": False, "blocked": True, "reason": "channel_health_p0", "health": rep}


def tick_flow(flow_id: str, *, skip_health: bool = False) -> dict:
    if not skip_health:
        gate = _gate_channel_health()
        if gate:
            return {"ok": False, "flowId": flow_id, "action": "blocked", **gate}

    fp = flow_path(flow_id)
    flow = load_json(fp)
    if not flow:
        return {"ok": False, "error": f"missing flow {fp}"}

    run = load_or_init_run(flow)
    poll_running_steps(flow, run)

    # 已有 running 则等完成
    if any((run["steps"][s["stepId"]].get("status") == "running") for s in flow.get("steps", [])):
        save_json_atomic(run_path(flow_id), run)
        return {"ok": True, "flowId": flow_id, "action": "waiting", "run": summarize(run)}

    nxt = next_pending_step(flow, run)
    if nxt:
        disp = dispatch_step(nxt, flow, run)
        save_json_atomic(run_path(flow_id), run)
        return {"ok": True, "flowId": flow_id, "action": "dispatched", "stepId": nxt["stepId"], "dispatch": disp, "run": summarize(run)}

    # 全绿？
    all_green = all(run["steps"][s["stepId"]].get("status") == "green" for s in flow.get("steps", []))
    if all_green:
        run["status"] = "completed"
        run["updatedAt"] = _now()
        save_json_atomic(run_path(flow_id), run)
        return {"ok": True, "flowId": flow_id, "action": "completed", "run": summarize(run)}

    save_json_atomic(run_path(flow_id), run)
    return {"ok": True, "flowId": flow_id, "action": "idle", "run": summarize(run)}


def summarize(run: dict) -> dict:
    steps = {}
    for k, v in (run.get("steps") or {}).items():
        steps[k] = {"status": v.get("status"), "taskId": v.get("taskId"), "artifactOk": v.get("artifactOk")}
    return {"status": run.get("status"), "currentStep": run.get("currentStep"), "steps": steps}


def list_flows() -> list[dict]:
    rows = []
    for fp in sorted(FLOWS_DIR.glob("*.json")):
        f = load_json(fp)
        if f:
            rows.append({"flowId": f.get("flowId", fp.stem), "label": f.get("label"), "status": f.get("status", "active")})
    return rows


def main(argv: list[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--flow", default="tb-001-pilot")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--start", action="store_true", help="重置并启动 flow run")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--poll-sec", type=int, default=60)
    args = ap.parse_args(argv[1:])

    if args.list:
        print(json.dumps(list_flows(), ensure_ascii=False, indent=2))
        return 0

    if args.start:
        fp = flow_path(args.flow)
        flow = load_json(fp)
        if not flow:
            print(json.dumps({"error": "flow not found"}, ensure_ascii=False))
            return 2
        run = init_run(flow)
        save_json_atomic(run_path(args.flow), run)
        log(f"started {args.flow}")

    if args.once or args.start:
        out = tick_flow(args.flow)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out.get("ok") else 1

    log(f"watch {args.flow} poll={args.poll_sec}s")
    while True:
        out = tick_flow(args.flow)
        if out.get("action") in ("dispatched", "completed", "failed"):
            log(json.dumps(out, ensure_ascii=False))
        time.sleep(args.poll_sec)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
