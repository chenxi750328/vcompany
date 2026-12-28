#!/usr/bin/env python3
"""wf-dispatch.py —— WORKFLOW「下一步」→「真派出去」的桥（STEP0 缺口）

为什么需要这一件：
  tools/workflow-instance.py 能算出实例的下一步（--next / --json 的 next 字段），
  但**没有任何东西消费它**：派单仍要人手工 `dispatch-poll.py --enqueue`。
  于是「完成一个 TASK 后自动派下一个」在系统里是不成立的。

本件只做一件事，且必须可被判据证伪：
  实例状态真源 → 取 next 节点 → 校验可派 → 入队 → 落事件

判据（tools/_test-wf-dispatch.py 三阶）：
  一阶 好例：next 节点卡 open ⇒ 真入队一条，rc=0，队列多一行
  二阶 推进：N1 结 -> next 变 N2 ⇒ 派的是 N2（不是重派 N1）
  三阶 负控：**桥断开时（WF_DISPATCH_MUTANT=1 只算不派）必须判红** —— 否则判据在测空气

退出码（三态 + 不混）：
  0 已派 / 流程已完成
  2 不派（在途 / 节点已完 / 节点无卡）——**不是错误**，是"本轮不该派"
  3 实例阻塞（blocked 非空）
  4 实例定义缺失
  5 派单失败（enqueue rc≠0）
  6 前置工具坏（workflow-instance 非 0/JSON 解析失败）
"""
import argparse
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
LEDGER = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
QUEUE = os.environ.get("DISPATCH_QUEUE") or os.path.join(ROOT, "data", "dispatch", "queue.jsonl")
EVENTS = os.environ.get("WF_DISPATCH_EVENTS") or os.path.join(ROOT, "data", "workflow", "wf-dispatch.jsonl")

# 终态判定唯一实现：tools/wf-semantics.py（评审阻断项 D2：这里曾自己写一份，
# 把 rejected 当"已完"，与实例侧"未完成"互斥 ⇒ 流程永久卡死）
_ws_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wf-semantics.py")
import importlib.util as _qiu
_qspec = _qiu.spec_from_file_location("wf_semantics", _ws_path)
_wsem = _qiu.module_from_spec(_qspec)
_qspec.loader.exec_module(_wsem)
INFLIGHT = {"enqueue", "delivered", "waiting", "deferred", "dispatch"}
TERMINAL = {"failed", "abandoned", "cancelled", "completed", "dead"}


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S+08:00", time.localtime())


def ledger_status(task_id):
    st = None
    try:
        with open(LEDGER, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("id") == task_id:
                    st = r.get("status")
    except FileNotFoundError:
        return None
    return st


RUNS = os.environ.get("DISPATCH_RUNS") or os.path.join(ROOT, "data", "dispatch", "runs.jsonl")


def last_queue_ev(task_id):
    last = None
    try:
        with open(QUEUE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except Exception:
                    continue
                if e.get("task_id") == task_id:
                    last = e.get("ev")
    except FileNotFoundError:
        return None
    return last


def last_run(task_id):
    """该 task 名下最近一次 run（末行胜）。"""
    row = None
    try:
        with open(RUNS, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("task") == task_id or r.get("task_id") == task_id:
                    row = r
    except FileNotFoundError:
        return None
    return row


def last_queue_item(task_id):
    """该 task 在队列折叠后的当前条目（含 lease_until / attempt_epoch）。"""
    path = os.environ.get("DISPATCH_QUEUE") or os.path.join(ROOT, "data/dispatch/queue.jsonl")
    events = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        return None
    spec = __import__("importlib.util", fromlist=["x"]).spec_from_file_location(
        "lib_dq", os.path.join(TOOLS, "lib-dispatch-queue.py"))
    m = __import__("importlib.util", fromlist=["x"]).module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.fold(events).get(task_id)


def inflight_verdict(task_id):
    """在途判定分三种，**不许共用一码**（两个不同原因共用一个码，人一定读成更坏的那个）：
       真在途       队列有未落终态的投递 且 该 run 还没结束        ⇒ (True,  "E_INFLIGHT")
       跑完没更新卡 队列在途 但 run 已 ended                      ⇒ (True,  "E_STALE_NOUPDATE")
       不派         队列没有在途事件                              ⇒ (False, "")
    """
    ev = last_queue_ev(task_id)
    if ev not in INFLIGHT:
        return False, "", ev
    # ★ 租约过期 ⇒ 不再算"在途"（架构席条件②的下游收益）：
    #   原实现把队列里的 queued 当成永远在途，实测把 S4「卡已 done 该派下一节点」卡在
    #   E_INFLIGHT（TSK-DEL-0178 卡已 done，队列那条 enqueue 却没人回收）。
    #   只在**写了 lease_until 且已过期**时放行；历史无 lease 的条目保持老行为（不误放）。
    it = last_queue_item(task_id)
    if it and it.get("lease_until"):
        try:
            from datetime import datetime as _dt
            if _dt.fromisoformat(it["lease_until"]) <= _dt.now(_dt.fromisoformat(it["lease_until"]).tzinfo):
                return False, "", "%s+LEASE_EXPIRED" % ev
        except (ValueError, TypeError):
            pass
    run = last_run(task_id)
    if run and run.get("ended_at"):
        return True, "E_STALE_NOUPDATE", ev
    return True, "E_INFLIGHT", ev


def instance_snapshot(flow):
    p = subprocess.run([sys.executable, os.path.join(TOOLS, "workflow-instance.py"),
                        "--flow", flow, "--json"],
                       capture_output=True, text=True, env=os.environ.copy())
    if p.returncode not in (0, 3):
        return None, "workflow-instance rc=%d %s" % (p.returncode, (p.stderr or p.stdout)[:200])
    try:
        return json.loads(p.stdout), None
    except Exception as e:
        return None, "snapshot 不是 JSON：%s" % e


def enqueue(task_id, seat, note):
    p = subprocess.run([sys.executable, os.path.join(TOOLS, "dispatch-poll.py"),
                        "--enqueue", "--task", task_id, "--seat", seat, "--note", note],
                       capture_output=True, text=True, env=os.environ.copy())
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def emit(rec):
    os.makedirs(os.path.dirname(EVENTS), exist_ok=True)
    with open(EVENTS, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main():
    ap = argparse.ArgumentParser(description="WORKFLOW 下一步派单桥")
    ap.add_argument("--flow", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    snap, err = instance_snapshot(a.flow)
    if snap is None:
        out = {"ok": False, "rc": 6, "code": "E_SNAPSHOT", "error": err, "flow": a.flow}
        print(json.dumps(out, ensure_ascii=False))
        return 6

    if snap.get("state") == "ledger_torn":
        out = {"flow": a.flow, "ok": False, "rc": 6, "code": "E_LEDGER_TORN",
               "action": "none", "error": snap.get("ledger_torn"),
               "message": "台账撕裂/读不全 ⇒ 拒绝推进（不拿旧值顶上、不派单）", "ts": now_iso()}
        emit(dict(out, node=None, task=None))
        print(json.dumps(out, ensure_ascii=False))
        return 6

    base = {"flow": a.flow, "instance_state": snap.get("state"),
            "counts": snap.get("counts"), "ts": now_iso()}

    if snap.get("state") == "done":
        out = dict(base, ok=True, rc=0, code="DONE", action="none", message="流程已完成，无下一步")
        print(json.dumps(out, ensure_ascii=False))
        return 0

    if snap.get("blocked"):
        out = dict(base, ok=False, rc=3, code="E_BLOCKED", action="none",
                   message="实例有阻塞节点，先解阻塞", blocked=snap["blocked"])
        print(json.dumps(out, ensure_ascii=False))
        return 3

    nxt = snap.get("next") or {}
    task = (nxt.get("task_ref") or "").strip()
    node = nxt.get("node")
    if not task:
        out = dict(base, ok=False, rc=2, code="E_NODE_NO_CARD", action="none", node=node,
                   message="下一步节点没有对应 TASK（需建单后才能派）")
        emit(dict(base, node=node, action="skip", code="E_NODE_NO_CARD"))
        print(json.dumps(out, ensure_ascii=False))
        return 2

    st = ledger_status(task)
    # 「成功终态」与「否决终态」必须分开（评审 D2）：否决不是完成，不能当"已派过了"静默跳过，
    # 要走 on_fail/ESCALATE，让流程按定义回退，而不是三方各自有理、流程原地不动。
    if _wsem.card_success(st):
        out = dict(base, ok=False, rc=2, code="E_NEXT_ALREADY_DONE", action="none",
                   node=node, task=task, task_status=st,
                   message="该节点卡已是成功终态，实例快照需刷新（不重复派）")
        emit(dict(base, node=node, task=task, action="skip", code="E_NEXT_ALREADY_DONE"))
        print(json.dumps(out, ensure_ascii=False))
        return 2
    if _wsem.card_dead(st):
        out = dict(base, ok=False, rc=3, code="E_CARD_DEAD", action="escalate",
                   node=node, task=task, task_status=st,
                   message="该节点卡已否决/撤回 ⇒ 不是完成：按 on_fail 回退或 ESCALATE，不派不改卡")
        emit(dict(base, node=node, task=task, action="escalate", code="E_CARD_DEAD"))
        print(json.dumps(out, ensure_ascii=False))
        return 3

    infl, code, last_ev = inflight_verdict(task)
    if infl:
        if code == "E_STALE_NOUPDATE":
            msg = ("投递已结束但卡没更新（run 已 ended，台账仍是 %s）⇒ 不重派，"
                   "要执行方/收口方把卡推进到终态，流程才会往前走" % st)
        else:
            msg = "该卡真在途（队列有未落终态的投递，且 run 未结束），不重复派"
        out = dict(base, ok=False, rc=2, code=code, action="none", node=node, task=task,
                   task_status=st, last_queue_ev=last_ev, message=msg)
        emit(dict(base, node=node, task=task, action="skip", code=code))
        print(json.dumps(out, ensure_ascii=False))
        return 2

    owner = (snap.get("owner") or {})
    seat = os.environ.get("WF_DISPATCH_SEAT") or owner.get("ag") or ""
    note = "wf-dispatch %s/%s %s" % (a.flow, node, (nxt.get("stage") or ""))

    if a.dry_run:
        out = dict(base, ok=True, rc=0, code="DRY_RUN", action="would_dispatch",
                   node=node, task=task, seat=seat, note=note)
        print(json.dumps(out, ensure_ascii=False))
        return 0

    # ★ 变异点：桥断裂（只算不派）。判据靠它证明自己真的在测"派没派"。
    if os.environ.get("WF_DISPATCH_MUTANT") == "1":
        out = dict(base, ok=True, rc=0, code="MUTANT_NOOP", action="pretended",
                   node=node, task=task, seat=seat)
        print(json.dumps(out, ensure_ascii=False))
        return 0

    rc, log = enqueue(task, seat, note)
    rec = dict(base, node=node, task=task, seat=seat, note=note,
               action="dispatch" if rc == 0 else "dispatch_failed", enqueue_rc=rc,
               enqueue_log=log.strip()[-300:])
    emit(rec)
    if rc != 0:
        out = dict(base, ok=False, rc=5, code="E_ENQUEUE_FAILED", action="dispatch_failed",
                   node=node, task=task, seat=seat, enqueue_rc=rc, log=log.strip()[-300:])
        print(json.dumps(out, ensure_ascii=False))
        return 5

    out = dict(base, ok=True, rc=0, code="DISPATCHED", action="dispatched",
               node=node, task=task, seat=seat, note=note)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
