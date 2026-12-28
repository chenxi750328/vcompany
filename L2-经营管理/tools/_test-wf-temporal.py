#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-wf-temporal.py — 判据：Temporal 驱动器真的在驱动（不是客户端自说）

要证的命题：
  ① 引擎+worker 起来后，一个 WORKFLOW 实例能从「节点执行」跑到「实例完成」；
  ② 判据红 ⇒ 返工边 / 到上限 ⇒ ESCALATE 停下等人（不无限绕）；
  ③ 人工决定能推进（approve 继续 / reject 终止）；
  ④ 负控：**worker 不在时，实例一个字都推不动** —— 证明进度来自引擎+worker，
     不是客户端脚本自己编的事件。

判据一律读磁盘事实（chain.json 事件流）+ 引擎查询（status），不看任何"我觉得"。

用法（要求引擎可达，默认 localhost:7234；judge 自带 worker）：
  python3 tools/_test-wf-temporal.py
  WF_ADDRESS=localhost:7234 python3 tools/_test-wf-temporal.py
退出码：0 全绿 / 1 有格红 / 3 引擎不可达
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIM = os.path.join(ROOT, "tools/flow-sim")
ADDR = os.environ.get("WF_ADDRESS") or "localhost:7234"
QUEUE = os.environ.get("WF_JUDGE_QUEUE") or ("judge-%d" % os.getpid())  # 每轮唯一队列：
# 固定队列名会被上一轮遗留的孤儿 worker 抢走任务（实测：孤儿持有已删除的 /tmp 夹具 ⇒ FileNotFoundError）
VENV_PY = os.environ.get("WF_VENV_PY") or os.path.join(SIM, "venv-temporal", "bin", "python")
if not os.path.exists(VENV_PY):
    VENV_PY = "/tmp/spike/venv-temporal/bin/python"

FAILS = []
CELLS = []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


def run(args, env=None, timeout=120):
    e = dict(os.environ, **(env or {}))
    return subprocess.run(args, capture_output=True, text=True, env=e, cwd=ROOT, timeout=timeout)


def events(run_dir):
    p = os.path.join(ROOT, run_dir, "chain.json")
    if not os.path.exists(p):
        return []
    try:
        d = json.load(open(p, encoding="utf-8"))
        return d if isinstance(d, list) else (d.get("events") or [])
    except Exception:
        return []


def wait_for(run_dir, pred, timeout=90, poll=1.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        ev = events(run_dir)
        if pred(ev):
            return True, ev
        time.sleep(poll)
    return False, events(run_dir)


def make_defs(tmp, cmd):
    d = json.load(open(os.path.join(ROOT, "data/workflow/sim/node_defs.json"), encoding="utf-8"))
    d["N7"]["machine"]["cmd"] = cmd
    d["N7"]["machine"]["cwd"] = ""
    p = os.path.join(tmp, "node_defs.json")
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p


def make_flow(tmp, fail_to="N7", loop_max=1):
    flow = {"flow_id": "WF-JUDGE", "title": "判据用流程", "owner": {"ag": "chenzhengqi"},
            "nodes": [{"id": "N7", "stage": "上库(CI状态)", "task_ref": "",
                       "on_pass": {"to": "DONE"},
                       "on_fail": [{"to": fail_to, "when": "判据红"}]}],
            "loops": [{"id": "L", "from": "N7", "to": fail_to, "max": loop_max}]}
    p = os.path.join(tmp, "flow.json")
    json.dump(flow, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p


def briefs(tmp):
    d = os.path.join(tmp, "briefs")
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "N7.txt"), "w", encoding="utf-8").write("判据用简报。\n")
    return d


def wf(*args, timeout=120):
    return run([VENV_PY, os.path.join(ROOT, "tools/wf.py")] + list(args),
               env={"WF_ADDRESS": ADDR, "WF_TASK_QUEUE": QUEUE}, timeout=timeout)


def main():
    print("=" * 72)
    print("判据：Temporal 驱动器（引擎 %s ｜ 队列 %s）" % (ADDR, QUEUE))
    print("=" * 72)

    r = wf("doctor", timeout=60)
    if r.returncode != 0:
        print("引擎不可达：%s" % (r.stdout + r.stderr)[:300])
        return 3

    tmp = tempfile.mkdtemp(prefix="wftest-")
    br = briefs(tmp)
    worker = None
    try:
        # ── 场景 A：绿命令 ⇒ pass ⇒ DONE ──
        defs_g = make_defs(tmp, "true")
        flow_g = make_flow(tmp)
        worker = subprocess.Popen([VENV_PY, os.path.join(SIM, "wf-worker.py"),
                                   "--address", ADDR, "--task-queue", QUEUE],
                                  env=dict(os.environ, SIM_NODE_DEFS=defs_g),
                                  cwd=ROOT, stdout=open("/tmp/wfjudge-A.log", "w"),
                                  stderr=subprocess.STDOUT)
        time.sleep(9)
        rd = "data/workflow/sim/judge-A"
        shutil.rmtree(os.path.join(ROOT, rd), ignore_errors=True)
        wf("start", "--id", "judgeA-%d" % os.getpid(), "--flow-def", flow_g, "--run-dir", rd, "--brief-dir", br)
        ok, ev = wait_for(rd, lambda e: any(x.get("type") == "INSTANCE_END" for x in e), timeout=120)
        types = [x.get("type") for x in ev]
        cell("A 绿命令：节点 pass 后实例走到 INSTANCE_END(DONE)",
             ok and "NODE_END" in types and any(x.get("final") == "DONE" for x in ev),
             "事件=%s" % types)

        # ── 场景 B：红 ⇒ ESCALATE ⇒ approve ⇒ 返工 pass ⇒ DONE ──
        defs_b = make_defs(tmp, "test -f {run_dir}/allow")
        flow_b = make_flow(tmp, fail_to="N7", loop_max=1)
        worker.terminate(); worker.wait(timeout=20)
        worker = subprocess.Popen([VENV_PY, os.path.join(SIM, "wf-worker.py"),
                                   "--address", ADDR, "--task-queue", QUEUE],
                                  env=dict(os.environ, SIM_NODE_DEFS=defs_b),
                                  cwd=ROOT, stdout=open("/tmp/wfjudge-B.log", "w"),
                                  stderr=subprocess.STDOUT)
        time.sleep(9)
        rd = "data/workflow/sim/judge-B"
        shutil.rmtree(os.path.join(ROOT, rd), ignore_errors=True)
        wf("start", "--id", "judgeB-%d" % os.getpid(), "--flow-def", flow_b, "--run-dir", rd, "--brief-dir", br)
        ok_esc, ev = wait_for(rd, lambda e: any(x.get("type") == "ESCALATE" for x in e), timeout=120)
        cell("B1 判据红 ⇒ 返工上限 ⇒ ESCALATE（不无限绕）", ok_esc,
             "事件=%s" % [x.get("type") for x in ev])
        open(os.path.join(ROOT, rd, "allow"), "w").close()   # 让返工这次能过
        wf("decide", "--id", "judgeB-%d" % os.getpid(), "--approve")
        ok_done, ev2 = wait_for(rd, lambda e: any(x.get("type") == "INSTANCE_END" for x in e), timeout=120)
        trail = [x for x in ev2 if x.get("type") == "NODE_END"]
        cell("B2 approve 后返工重跑并走到 DONE",
             ok_done and [t.get("verdict") for t in trail] == ["fail", "pass"],
             "NODE_END 判定=%s" % [t.get("verdict") for t in trail])

        # ── 场景 C：reject ⇒ REJECTED 终止 ──
        rd = "data/workflow/sim/judge-C"
        shutil.rmtree(os.path.join(ROOT, rd), ignore_errors=True)
        wf("start", "--id", "judgeC-%d" % os.getpid(), "--flow-def", flow_b, "--run-dir", rd, "--brief-dir", br)
        ok_esc2, _ = wait_for(rd, lambda e: any(x.get("type") == "ESCALATE" for x in e), timeout=120)
        wf("decide", "--id", "judgeC-%d" % os.getpid(), "--reject")
        st = wait_for(rd, lambda e: bool(e), timeout=5)[1]
        time.sleep(6)
        r = wf("status", "--id", "judgeC-%d" % os.getpid())
        body = r.stdout or ""
        st = json.loads(body) if body.strip().startswith("{") else {}
        trail_c = (st.get("status") or {}).get("trail") or []
        has_end = any(x.get("type") == "INSTANCE_END" for x in events(rd))
        # reject 的语义：引擎侧 COMPLETED，但**没有** INSTANCE_END(DONE)，且只跑过一轮
        cell("C reject ⇒ 实例终止（无 INSTANCE_END，只跑一轮）",
             ok_esc2 and st.get("state") == "COMPLETED" and not has_end and len(trail_c) == 1,
             "state=%s trail=%s INSTANCE_END=%s" % (st.get("state"), trail_c, has_end))

        # ── 场景 D 负控：没有 worker 的队列 ⇒ 一个字都推不动 ──
        r = run([VENV_PY, os.path.join(ROOT, "tools/wf.py"), "start", "--id", "judgeD-%d" % os.getpid(),
                 "--flow-def", flow_g, "--run-dir", "data/workflow/sim/judge-D", "--brief-dir", br],
                env={"WF_ADDRESS": ADDR, "WF_TASK_QUEUE": "judge-noworker"}, timeout=90)
        time.sleep(15)
        ev_d = events("data/workflow/sim/judge-D")
        cell("D 负控：无 worker ⇒ 实例不产生任何节点事件（进度来自引擎+worker）",
             ev_d == [] and r.returncode == 0,
             "事件数=%d（rc=%d；rc 必须为 0——wf.py 自身失败时负控会假绿）" % (len(ev_d), r.returncode))
    finally:
        if worker:
            worker.terminate()
            try:
                worker.wait(timeout=15)
            except Exception:
                worker.kill()
        shutil.rmtree(tmp, ignore_errors=True)

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
