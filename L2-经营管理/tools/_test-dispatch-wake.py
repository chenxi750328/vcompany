#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/_test-dispatch-wake.py — TSK-GRV-0354（D-1..D-4）三阶自证

判据件口径（总裁 2026-12-01 口径「evidence before claims」）：
  一阶 坏例必须红 —— 注入坏实例（假 delivered 行 / 拒单推进代次 / 僵尸隐形），判据必须变红；
  二阶 好例必须绿 —— 正常路径（真投 / 正常 reap / 窗口内 ack_pending）必须绿；
  三阶 不误放     —— 真僵尸（终态无 reaped_at）仍可见；ack_pending 超时必须收敛成明确终态。

零生产污染：队列/台账/会话全在 /tmp 沙箱（DISPATCH_QUEUE / AG_CHAT_STORE / RUN_LAYER_RUNS /
DISPATCH_REGISTRY / DSH_HOME 全指 /tmp），外设（网关会话表、ag-chat 投递）用桩替换。
生产的两份台账只读不写。

用法：python3 tools/_test-dispatch-wake.py [--verbose]
退出码：0 全绿 / 1 有红
"""
from __future__ import annotations
import argparse, contextlib, importlib.util, io, json, os, re, shutil, subprocess, sys, tempfile
import datetime, types

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(BASE, "tools")
POLL = os.path.join(TOOLS, "dispatch-poll.py")
RUNL = os.path.join(TOOLS, "run-layer.py")
SANDBOX = tempfile.mkdtemp(prefix="tskgrv0354-")
VERBOSE = False
FAILS = []
N = 0


def ck(name, cond, detail=None):
    global N
    N += 1
    ok = bool(cond)
    print(("  ✅ " if ok else "  ❌ ") + name)
    if not ok:
        FAILS.append({"case": name, "detail": detail})
        if detail is not None:
            print("     detail: " + json.dumps(detail, ensure_ascii=False)[:600])
    elif VERBOSE and detail is not None:
        print("     detail: " + json.dumps(detail, ensure_ascii=False)[:400])
    return ok


def iso(dt):
    return dt.astimezone().isoformat(timespec="seconds")


def now_dt():
    return datetime.datetime.now().astimezone()


def write_jsonl(path, rows):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def read_jsonl(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    except FileNotFoundError:
        pass
    return out


def last_ev(path, task):
    evs = [e for e in read_jsonl(path) if e.get("task_id") == task]
    return evs[-1] if evs else None


def sandbox_env(**kw):
    e = dict(os.environ)
    e.update({k: str(v) for k, v in kw.items()})
    return e


def run(cmd, env, timeout=300):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, cwd=BASE)
    return p.returncode, (p.stdout or ""), (p.stderr or "")


def last_json(text):
    for line in reversed((text or "").strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except Exception:
                continue
    return {}


# ══════════════════════════════════════════════════════════════════════════════
# T1 · D-1 判据：ev=delivered 必须有 chats.jsonl 里的真投/acked 证据
# ══════════════════════════════════════════════════════════════════════════════

def t1_delivery_audit():
    print("\n[T1] D-1 判据：ev=delivered 必须有真投/acked 证据（dispatch-poll --delivery-audit）")
    d = os.path.join(SANDBOX, "t1")
    q = os.path.join(d, "queue.jsonl")
    ch = os.path.join(d, "chats.jsonl")
    sid = "session-03540000-0000-0000-0000-000000000001"
    ts = iso(now_dt())
    # ★ 2026-12-01：审计口同时读**摘要台账**（死信）。原实现只隔离 queue/chats，
    #   摘要台账仍是生产的 ⇒ 生产里任何一条死信都会把沙箱判据拖红（实测 T1 二阶/三阶
    #   因生产 digest 里 1 条死信恒红，红的理由与本节断言无关）。沙箱审计必须连 digest 一起隔离。
    dg = os.path.join(d, "digest.jsonl")
    env = sandbox_env(DISPATCH_QUEUE=q, AG_CHAT_STORE=ch, AG_CHAT_DIGEST=dg)

    # —— 一阶（坏例必须红）：队列说 delivered，chats 说 deferred ——
    write_jsonl(q, [
        {"ev": "enqueue", "task_id": "T-BAD", "session_id": sid, "ts": ts},
        {"ev": "delivered", "task_id": "T-BAD", "session_id": sid, "chat_id": "chat-bad", "ts": ts},
    ])
    write_jsonl(ch, [
        {"chat_id": "chat-bad", "to": sid, "state": "deferred", "delivered_real": False,
         "send_args": {"delivery": "defer"}, "sent_at": ts},
    ])
    rc, out, _err = run([sys.executable, POLL, "--delivery-audit"], env)
    j = last_json(out)
    ck("一阶 D-1：队列 delivered + chats deferred ⇒ 判红（rc=1）", rc == 1, {"rc": rc, "json": j})
    ck("一阶 D-1：红得可归因（点名 chat_state=deferred）",
       (j.get("red_rows") or [{}])[0].get("chat_state") == "deferred", j.get("red_rows"))

    # —— 二阶（好例必须绿）：真投 / acked 证据 ——
    write_jsonl(q, [
        {"ev": "enqueue", "task_id": "T-OK1", "session_id": sid, "ts": ts},
        {"ev": "delivered", "task_id": "T-OK1", "session_id": sid, "chat_id": "chat-real", "ts": ts},
        {"ev": "enqueue", "task_id": "T-OK2", "session_id": sid, "ts": ts},
        {"ev": "delivered", "task_id": "T-OK2", "session_id": sid, "chat_id": "chat-acked", "ts": ts},
    ])
    write_jsonl(ch, [
        {"chat_id": "chat-real", "to": sid, "state": "sent", "delivered_real": True,
         "send_args": {"delivery": "direct"}, "sent_at": ts},
        {"chat_id": "chat-acked", "to": sid, "state": "acked_running", "delivered_real": False,
         "send_args": {"delivery": "direct"}, "sent_at": ts},
    ])
    rc, out, _err = run([sys.executable, POLL, "--delivery-audit"], env)
    j = last_json(out)
    ck("二阶 D-1：delivered_real=true 与 acked_running 都判绿（rc=0）", rc == 0 and j.get("green") == 2,
       {"rc": rc, "json": j})

    # —— 三阶（不误放）：ev=deferred 本身不是红（它照实说"没投"）；缺凭据的 delivered 仍是红 ——
    write_jsonl(q, [
        {"ev": "enqueue", "task_id": "T-DEF", "session_id": sid, "ts": ts},
        {"ev": "deferred", "task_id": "T-DEF", "session_id": sid, "chat_id": "chat-x",
         "delivered_real": False, "delivery": "defer", "ts": ts},
    ])
    rc, out, _err = run([sys.executable, POLL, "--delivery-audit"], env)
    j = last_json(out)
    ck("三阶 D-1：只有 deferred 事件（没有假 delivered）⇒ 不误判为红（rc=0）",
       rc == 0 and j.get("delivered_rows") == 0, {"rc": rc, "json": j})
    write_jsonl(q, [{"ev": "enqueue", "task_id": "T-NOCID", "session_id": sid, "ts": ts},
                    {"ev": "delivered", "task_id": "T-NOCID", "session_id": sid, "ts": ts}])
    rc, out, _err = run([sys.executable, POLL, "--delivery-audit"], env)
    j = last_json(out)
    ck("三阶 D-1：delivered 没带 chat_id（无凭据）⇒ 仍判红", rc == 1, {"rc": rc, "json": j})


# ══════════════════════════════════════════════════════════════════════════════
# T2 · D-1 代码路径：defer 必须写 ev=deferred，direct 才写 ev=delivered
# ══════════════════════════════════════════════════════════════════════════════

STUB = r'''#!/usr/bin/env python3
# ag-chat 投递桩（判据用）：只做两件事——① 往 chats.jsonl 追加一行 ② 打 JSON 回协议码
import json, os, sys, time
MODE = os.environ.get("STUB_MODE", "defer")
args = sys.argv[1:]
sid = args[args.index("--to") + 1] if "--to" in args else "session-?"
cid = "chat-stub-%d" % int(time.time() * 1000)
ts = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
store = os.environ["AG_CHAT_STORE"]
row = {"chat_id": cid, "to": sid, "sent_at": ts,
       "send_args": {"delivery": ("defer" if MODE == "defer" else "direct")},
       "state": ("deferred" if MODE == "defer" else "replied"),
       "delivered_real": (MODE != "defer")}
with open(store, "a", encoding="utf-8") as f:
    f.write(json.dumps(row, ensure_ascii=False) + "\n")
with open(os.environ["STUB_CALLS"], "a", encoding="utf-8") as f:
    f.write(cid + "\n")
code = 2 if MODE == "defer" else 0
print(json.dumps({"ok": code == 0, "code": code, "chat_id": cid, "to": sid,
                  "state": row["state"], "delivery": row["send_args"]["delivery"]}, ensure_ascii=False))
sys.exit(code)
'''


def t2_deliver_path():
    print("\n[T2] D-1 代码路径：dispatch-poll --once 真跑（ag-chat 用桩，队列/会话/台账全沙箱）")
    d = os.path.join(SANDBOX, "t2")
    os.makedirs(d, exist_ok=True)
    stub = os.path.join(d, "stub-ag-chat.py")
    with open(stub, "w", encoding="utf-8") as f:
        f.write(STUB)
    home = os.path.join(d, "dshhome")
    sid = "session-03540000-0000-0000-0000-00000000000a"
    os.makedirs(os.path.join(home, "sessions", "proj", sid), exist_ok=True)
    q = os.path.join(d, "queue.jsonl")
    ch = os.path.join(d, "chats.jsonl")
    calls = os.path.join(d, "calls.log")
    runs = os.path.join(d, "runs.jsonl")
    reg = os.path.join(d, "registry.jsonl")
    open(ch, "a").close()
    open(calls, "a").close()
    write_jsonl(runs, [])
    write_jsonl(reg, [])
    ts = iso(now_dt())
    common = dict(DISPATCH_QUEUE=q, AG_CHAT_STORE=ch, DISPATCH_AGCHAT=stub, STUB_CALLS=calls,
                  # 摘要台账同样必须沙箱化：审计口会读它判死信，指向生产 ⇒ 生产欠账拖红沙箱断言
                  AG_CHAT_DIGEST=os.path.join(d, "digest.jsonl"),
                  DSH_HOME=home, RUN_LAYER_RUNS=runs, DISPATCH_REGISTRY=reg,
                  DISPATCH_SCHEDULE=os.path.join(d, "schedule.jsonl"),
                  DISPATCH_HEARTBEAT=os.path.join(d, "heartbeat.jsonl"),
                  DISPATCH_TRIAGE=os.path.join(d, "triage.jsonl"),
                  DISPATCH_STALE_MIN=120)

    # 二阶（好例必须绿）：defer 口径 ⇒ 只能写 ev=deferred，不许写 ev=delivered
    write_jsonl(q, [{"ev": "enqueue", "task_id": "T-DEFER", "session_id": sid,
                     "target_seat": "陈方瑟", "spec_hash": "spec-1", "note": "判据用", "ts": ts}])
    rc, out, err = run([sys.executable, POLL, "--once"], sandbox_env(STUB_MODE="defer", **common))
    ev = last_ev(q, "T-DEFER")
    ck("二阶 D-1：defer 口径 ⇒ 队列事件写 ev=deferred（不是 delivered）",
       (ev or {}).get("ev") == "deferred", {"rc": rc, "ev": ev, "out": out[-300:], "err": err[-200:]})
    ck("二阶 D-1：deferred 事件带 delivered_real=false + delivery=defer",
       (ev or {}).get("delivered_real") is False and (ev or {}).get("delivery") == "defer", ev)
    ck("二阶 D-1：整条队列里没有 ev=delivered（没有假投）",
       not any(e.get("ev") == "delivered" for e in read_jsonl(q)), read_jsonl(q))
    ck("二阶 D-1：输出行区分「实投 / 延后」，不把延后算成实投",
       "延后(未唤醒)" in out and "实投 0" in out, out[-200:])

    # 三阶（不误放）：同一指纹再跑一轮 ⇒ 不重复投（deferred-hold），调用数不增
    n_calls_before = len(read_jsonl(calls))
    rc2, out2, _e2 = run([sys.executable, POLL, "--once"], sandbox_env(STUB_MODE="defer", **common))
    n_calls_after = len(read_jsonl(calls))
    ck("三阶 D-1：deferred 后同指纹不重复投（.ag-chat 调用数不变）",
       n_calls_after == n_calls_before, {"before": n_calls_before, "after": n_calls_after})
    ck("三阶 D-1：不重复投时输出写明 deferred-hold",
       "deferred-hold" in out2 or "延后保持 1" in out2, out2[-200:])

    # 二阶：真投口径 ⇒ ev=delivered + delivered_real=true
    write_jsonl(q, [{"ev": "enqueue", "task_id": "T-DIRECT", "session_id": sid,
                     "target_seat": "陈方瑟", "spec_hash": "spec-2", "note": "判据用", "ts": ts}])
    rc3, out3, _e3 = run([sys.executable, POLL, "--once"], sandbox_env(STUB_MODE="direct", **common))
    ev3 = last_ev(q, "T-DIRECT")
    ck("二阶 D-1：真投口径 ⇒ ev=delivered 且 delivered_real=true",
       (ev3 or {}).get("ev") == "delivered" and (ev3 or {}).get("delivered_real") is True,
       {"rc": rc3, "ev": ev3})
    rc4, out4, _e4 = run([sys.executable, POLL, "--delivery-audit"], sandbox_env(**common))
    j4 = last_json(out4)
    ck("二阶 D-1：本条队列 --delivery-audit 判绿（delivered 全有真凭据）", rc4 == 0 and j4.get("red") == 0,
       {"rc": rc4, "json": j4})

    # —— 一阶（坏例必须红）：把"按 rc 就当已投"的旧写法注回一份副本 ⇒ 污染台账 ⇒ 判据必红 ——
    #   副本放在 <sandbox>/mutroot/tools/ 下：dispatch-poll 的 BASE 由文件位置推出，
    #   必须让它指向沙箱 root（生产路径一个都不许落笔）。
    mutroot = os.path.join(d, "mutroot")
    mutdir = os.path.join(mutroot, "tools")
    os.makedirs(mutdir, exist_ok=True)
    shutil.copy(os.path.join(TOOLS, "usage_rc.py"), os.path.join(mutdir, "usage_rc.py"))
    # 折叠实现是同目录的相对加载（lib-dispatch-queue.py）——副本也得带上，否则 _dq() 直接炸
    shutil.copy(os.path.join(TOOLS, "lib-dispatch-queue.py"),
                os.path.join(mutdir, "lib-dispatch-queue.py"))
    src = open(POLL, encoding="utf-8").read()
    old = '        if ok and info.get("real"):'
    new = '        if ok:'
    ck("一阶 D-1：变异点仍在源码里（'if ok and info.get(\"real\")' 恰好一处）", src.count(old) == 1)
    mpath = os.path.join(mutdir, "dispatch-poll-old.py")
    with open(mpath, "w", encoding="utf-8") as f:
        f.write(src.replace(old, new))
    q_mut = os.path.join(d, "queue-mut.jsonl")
    ch_mut = os.path.join(d, "chats-mut.jsonl")
    open(ch_mut, "a").close()
    write_jsonl(q_mut, [{"ev": "enqueue", "task_id": "T-MUT", "session_id": sid,
                         "target_seat": "陈方瑟", "spec_hash": "spec-3", "note": "判据用", "ts": ts}])
    envm = sandbox_env(STUB_MODE="defer", **dict(common, DISPATCH_QUEUE=q_mut, AG_CHAT_STORE=ch_mut,
                                                 DISPATCH_AGCHAT=stub, STUB_CALLS=calls))
    rc5, out5, err5 = run([sys.executable, mpath, "--once"], envm)
    ev5 = last_ev(q_mut, "T-MUT")
    ck("一阶 D-1：旧代码（按 rc 就写 delivered）确实造出假 delivered 行 ⇒ 判据必须红",
       (ev5 or {}).get("ev") == "delivered"
       and run([sys.executable, POLL, "--delivery-audit"], envm)[0] == 1,
       {"ev": ev5, "rc": rc5, "out": out5[-300:], "err": err5[-500:]})


# ══════════════════════════════════════════════════════════════════════════════
# run-layer 沙箱装载器（外设边界打桩：网关会话表 / 会话文件 mtime / ack 探针）
# ══════════════════════════════════════════════════════════════════════════════

_SEQ = [0]


def load_runl(runs_path, source=None, sessions=None, ack=None, idle=None):
    src = source or RUNL
    _SEQ[0] += 1
    os.environ["RUN_LAYER_RUNS"] = runs_path          # 模块级 RUNS 在 import 时读
    spec = importlib.util.spec_from_file_location("runl_%d" % _SEQ[0], src)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.sessions_cached = lambda: (sessions if sessions is not None else {})
    m.session_idle_min = lambda sid: (None if idle is None else idle)
    # 外设写口打桩：台账 patch / token 归因都会写**生产**文件，判据件只验核 run 表语义。
    m.ledger_patch = lambda *a, **k: None
    m.attribute_token = lambda *a, **k: None
    if ack is not None:
        m.ack_turn = lambda sid, needle, since_ms, tail=600: ack
    return m


def status_json(m):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        m.cmd_status(types.SimpleNamespace(run_id=None))
    return last_json(buf.getvalue())


def row(m, run_id):
    return m.rows().get(run_id) or {}


def n_rows(runs_path, run_id):
    return sum(1 for r in read_jsonl(runs_path) if r.get("run_id") == run_id)


# ══════════════════════════════════════════════════════════════════════════════
# T3 · D-2 代次不被拒单毒化
# ══════════════════════════════════════════════════════════════════════════════

def t3_session_gen():
    print("\n[T3] D-2 被拒的 cannot_start(duplicate_task) 不得推进代次、不得毒化前一条 run")
    d = os.path.join(SANDBOX, "t3")
    os.makedirs(d, exist_ok=True)
    runs = os.path.join(d, "runs.jsonl")
    res = os.path.join(d, "run-A.result.json")
    with open(res, "w", encoding="utf-8") as f:
        json.dump({"run_id": "run-A", "summary": "真干完了", "done": True}, f)
    sid = "session-03540000-0000-0000-0000-0000000000b1"
    old = iso(now_dt() - datetime.timedelta(minutes=30))
    future = iso(now_dt() + datetime.timedelta(minutes=30))
    rowA = {"run_id": "run-A", "ag": "chenfangse", "seat": "陈方瑟", "session": sid,
            "session_gen": 2, "session_gen_basis": "ledger_run_ordinal", "task": "TSK-X",
            "state": "running", "observed_running": True, "running_since": old, "started_at": old,
            "deadline_at": future, "sla_sec": 1800, "result_path": res,
            "reaped_at": None, "ack_by_turn": True, "ack_pending": False}
    rowB = {"run_id": "run-B", "ag": "chenfangse", "seat": "陈方瑟", "session": sid,
            "session_gen": 3, "session_gen_basis": "ledger_run_ordinal", "task": "TSK-X",
            "state": "cannot_start", "reason": "duplicate_task", "exit_code": 3,
            "started_at": iso(now_dt() - datetime.timedelta(minutes=29)),
            "ended_at": iso(now_dt() - datetime.timedelta(minutes=29)),
            "deadline_at": future, "reaped_at": None}
    write_jsonl(runs, [rowA, rowB])

    m = load_runl(runs, sessions={})
    m.reconcile(verbose=False)
    a = row(m, "run-A")
    ck("二阶 D-2：前一条真干完的 run 仍是可判的终态（completed），没被毒化成 unknown",
       a.get("state") == "completed", {"state": a.get("state"), "reason": a.get("reason")})
    ck("二阶 D-2：completed 带 exit_code=0 与结果文件证据",
       a.get("exit_code") == 0 and a.get("output_available") is True, a)
    ck("二阶 D-2：账本里没有 unknown / ambiguous_session_shared",
       not any(r.get("state") == "unknown" or r.get("reason") == "ambiguous_session_shared"
               for r in read_jsonl(runs)), read_jsonl(runs))
    ck("二阶 D-2：拒单不占代次 —— next_session_gen 返回 3（不是 4）", m.next_session_gen(sid) == 3,
       m.next_session_gen(sid))

    # 一阶（坏例必须红）：把 counts_generation 注回"什么都算"的旧口径 ⇒ 前一条 run 变 unknown
    src = open(RUNL, encoding="utf-8").read()
    old_body = ('    if d.get("dry_run"):\n        return False\n    return d.get("state") in GEN_STATES')
    ck("一阶 D-2：变异点仍在源码里（counts_generation 函数体）", src.count(old_body) == 1)
    mpath = os.path.join(d, "run-layer-old.py")
    with open(mpath, "w", encoding="utf-8") as f:
        f.write(src.replace(old_body, "    return True"))
    runs_mut = os.path.join(d, "runs-mut.jsonl")
    write_jsonl(runs_mut, [rowA, rowB])
    mo = load_runl(runs_mut, source=mpath, sessions={})
    mo.reconcile(verbose=False)
    ao = row(mo, "run-A")
    ck("一阶 D-2：旧口径（拒单也占代次）确实把 run-A 判成 unknown/ambiguous_session_shared ⇒ 判据有牙",
       ao.get("state") == "unknown" and ao.get("reason") == "ambiguous_session_shared",
       {"state": ao.get("state"), "reason": ao.get("reason")})


# ══════════════════════════════════════════════════════════════════════════════
# T4 · D-3 ack_pending：可见 / 不假成功不假失败 / 超时收敛
# ══════════════════════════════════════════════════════════════════════════════

def _ack_row(sid, minutes_ago, run_id="run-C"):
    t = iso(now_dt() - datetime.timedelta(minutes=minutes_ago))
    return {"run_id": run_id, "ag": "chenfangse", "seat": "陈方瑟", "session": sid,
            "session_gen": 1, "task": "TSK-ACK", "state": "running", "observed_running": True,
            "running_since": t, "started_at": t, "ack_pending": True, "ack_by_turn": False,
            "deadline_at": iso(now_dt() + datetime.timedelta(minutes=30)), "sla_sec": 1800,
            "reaped_at": None, "result_path": os.path.join(SANDBOX, "t4", "none.json")}


def t4_ack_pending():
    print("\n[T4] D-3 ack_pending：状态可见、不冒充成功/失败、超时收敛成 ack_timeout 终态")
    d = os.path.join(SANDBOX, "t4")
    os.makedirs(d, exist_ok=True)
    sid = "session-03540000-0000-0000-0000-0000000000c1"
    runs = os.path.join(d, "runs.jsonl")

    # 三阶（不误放）：窗口内 ⇒ 必须还是 pending，既不判成功也不判失败
    write_jsonl(runs, [_ack_row(sid, 1)])
    m = load_runl(runs, sessions={sid: {"running": True}}, ack={"acked": False, "reason": "stub"})
    m.reconcile(verbose=False)
    r = row(m, "run-C")
    ck("三阶 D-3：窗口内 ack_pending 保持 pending（state=running、ack_pending=true）",
       r.get("state") == "running" and r.get("ack_pending") is True, r)
    ck("三阶 D-3：pending 不伪造成功也不判失败（exit_code=None）", r.get("exit_code") is None, r)
    st = status_json(m)
    ck("三阶 D-3：status 里看得见 ack_pending（计数=1）", st.get("ack_pending") == 1, st)

    # 三阶：超窗 ⇒ 收敛成 ack_timeout 终态（exit_code=None），且重复对账不重写
    write_jsonl(runs, [_ack_row(sid, 30)])
    m = load_runl(runs, sessions={sid: {"running": True}}, ack={"acked": False, "reason": "stub"})
    m.reconcile(verbose=False)
    r = row(m, "run-C")
    ck("三阶 D-3：超窗 ⇒ 收敛为 ack_timeout 终态", r.get("state") == "ack_timeout", r)
    ck("三阶 D-3：ack_timeout 的 exit_code 保持 None（不伪造 0）", r.get("exit_code") is None, r)
    ck("三阶 D-3：reason=ack_not_observed（红得可归因）", r.get("reason") == "ack_not_observed", r)
    n1 = n_rows(runs, "run-C")
    m.reconcile(verbose=False)
    ck("三阶 D-3：重复对账不重复写终态行（幂等）", n_rows(runs, "run-C") == n1,
       {"before": n1, "after": n_rows(runs, "run-C")})
    st = status_json(m)
    ck("三阶 D-3：ack_timeout 在 status 里可见（states.ack_timeout=1）",
       (st.get("states") or {}).get("ack_timeout") == 1, st)

    # 二阶（好例必须绿）：窗口外补到 turn ⇒ 补记 ack_by_turn/ack_late，state 仍是 running
    write_jsonl(runs, [_ack_row(sid, 30)])
    m = load_runl(runs, sessions={sid: {"running": True}},
                  ack={"acked": True, "turn": 471, "at": "21:11:07", "how": "run_id"})
    m.reconcile(verbose=False)
    r = row(m, "run-C")
    ck("二阶 D-3：窗口外补到 turn ⇒ ack_by_turn=true / ack_late=true",
       r.get("ack_by_turn") is True and r.get("ack_late") is True and r.get("ack_turn") == 471, r)
    ck("二阶 D-3：补到 ack 不改写执行态（state 仍 running、exit_code 仍 None）",
       r.get("state") == "running" and r.get("exit_code") is None, r)
    n2 = n_rows(runs, "run-C")
    m.reconcile(verbose=False)
    ck("二阶 D-3：补记 ack 幂等（不重复追加）", n_rows(runs, "run-C") == n2,
       {"before": n2, "after": n_rows(runs, "run-C")})


# ══════════════════════════════════════════════════════════════════════════════
# T5 · D-4 status.zombies = 已判定未回收
# ══════════════════════════════════════════════════════════════════════════════

def t5_zombies():
    print("\n[T5] D-4 status.zombies 必须并入「已判定未回收」（unknown / 超窗 cannot_start / ack_timeout）")
    d = os.path.join(SANDBOX, "t5")
    os.makedirs(d, exist_ok=True)
    sid = "session-03540000-0000-0000-0000-0000000000d1"
    runs = os.path.join(d, "runs.jsonl")
    past = iso(now_dt() - datetime.timedelta(minutes=40))
    old = iso(now_dt() - datetime.timedelta(minutes=90))

    ledger = [
        {"run_id": "run-Z1", "session": sid, "state": "unknown", "reason": "ambiguous_session_shared",
         "exit_code": None, "started_at": old, "ended_at": old, "deadline_at": old, "reaped_at": None},
        {"run_id": "run-Z2", "session": sid, "state": "cannot_start", "reason": "duplicate_task",
         "exit_code": 3, "started_at": past, "ended_at": past, "deadline_at": past, "reaped_at": None},
        {"run_id": "run-Z3", "session": sid, "state": "ended_no_output", "exit_code": 66,
         "reason": "no_result_file",
         "started_at": past, "ended_at": past, "deadline_at": past, "reaped_at": None},
        {"run_id": "run-Z4", "session": sid, "state": "completed", "exit_code": 0,
         "started_at": past, "ended_at": past, "reaped_at": iso(now_dt())},
    ]
    write_jsonl(runs, ledger)
    m = load_runl(runs, sessions={})
    st = status_json(m)
    ck("三阶 D-4：已判定未回收的 run 全部可见（unknown/超窗 cannot_start/ended_no_output ⇒ 3）",
       st.get("zombies") == 3, st)
    ids = sorted(x.get("run_id") for x in (st.get("zombies_pending_reap") or []))
    ck("三阶 D-4：僵尸逐条可点（run_id + state + reason）",
       ids == ["run-Z1", "run-Z2", "run-Z3"]
       and all(x.get("reason") for x in (st.get("zombies_pending_reap") or [])), st.get("zombies_pending_reap"))
    ck("三阶 D-4：已回收的 run 不算僵尸（run-Z4 不在列表）", "run-Z4" not in ids, ids)
    ck("三阶 D-4：僵尸按态分解可见", (st.get("zombies_by_state") or {}) ==
       {"unknown": 1, "cannot_start": 1, "ended_no_output": 1}, st.get("zombies_by_state"))

    # 一阶（坏例必须红）：把 zombies 口径注回只数 completed/failed/timeout/cancelled 的旧实现
    src = open(RUNL, encoding="utf-8").read()
    old_line = 'zombies = [r for r in rs.values() if r["state"] in JUDGED and not r.get("reaped_at")]'
    ck("一阶 D-4：变异点仍在源码里（zombies 行）", src.count(old_line) == 1)
    mpath = os.path.join(d, "run-layer-old.py")
    with open(mpath, "w", encoding="utf-8") as f:
        f.write(src.replace(old_line, 'zombies = [r for r in rs.values() '
                                      'if r["state"] in _ZOMBIE_STATES and not r.get("reaped_at")]'))
    mo = load_runl(runs, source=mpath, sessions={})
    sto = status_json(mo)
    ck("一阶 D-4：旧口径在异常态上报 0（「僵尸=0」是假的）⇒ 新口径报 3，判据有牙",
       sto.get("zombies") == 0 and st.get("zombies") == 3,
       {"old": sto.get("zombies"), "new": st.get("zombies")})

    # 二阶（好例必须绿）：正常 reap ⇒ 僵尸归零
    m2 = load_runl(runs, sessions={})
    with contextlib.redirect_stdout(io.StringIO()):
        m2.cmd_reap(types.SimpleNamespace(all=True))
    st2 = status_json(m2)
    ck("二阶 D-4：正常 reap 后 status.zombies 归零", st2.get("zombies") == 0, st2)

    # 三阶（不误放）：新造真僵尸，reap 之前必须仍可见（不许因为"想让它归零"而隐形）
    with open(runs, "a", encoding="utf-8") as f:
        f.write(json.dumps({"run_id": "run-Z5", "session": sid, "state": "timeout",
                            "timeout_kind": "run_sla", "exit_code": 2, "started_at": past,
                            "ended_at": past, "deadline_at": past, "reaped_at": None},
                           ensure_ascii=False) + "\n")
    st3 = status_json(m)
    ck("三阶 D-4：真僵尸（终态无 reaped_at）仍在 status 里可见",
       st3.get("zombies") == 1
       and (st3.get("zombies_pending_reap") or [{}])[0].get("run_id") == "run-Z5", st3)


def main():
    global VERBOSE
    ap = argparse.ArgumentParser()
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    VERBOSE = a.verbose
    print("[TSK-GRV-0354] 三阶自证 · 沙箱=%s" % SANDBOX)
    t1_delivery_audit()
    t2_deliver_path()
    t3_session_gen()
    t4_ack_pending()
    t5_zombies()
    print("\n[结果] 断言 %d 条 · 红 %d 条" % (N, len(FAILS)))
    if FAILS:
        for f in FAILS:
            print("  ❌ %s" % f["case"])
        print("[sandbox] %s（保留供复核）" % SANDBOX)
        return 1
    print("✅ 全绿")
    shutil.rmtree(SANDBOX, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
