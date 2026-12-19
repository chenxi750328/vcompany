#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test-run-0475.py — TSK-DEL-0475 负例回归（不依赖真实会话）

对应验收项（逐条）：
  T2 ← AC⑧②   start 后零写动作、超 SLA 后账本必须出 timeout 行（timeout_kind=run_sla、ended_at=deadline_at）
           ——「该变却不变」：修前（到场判决只存在于 wait 的观测时刻）必红
  T3 ← AC⑦③   live 态同 task 不得第二条；拒绝 reason=duplicate_task + 冲突 run_id + 冲突 state
  T4 ← AC⑦④   同 session 同 task 起两条 ⇒ 第二条被拒（duplicate_task 优先于 session_busy，两个枚举不同串）
  T5 ← AC⑦④⑤ status: state=running 但 running_now=false ⇒ state_lag=true + suggested_action
  T6 ← AC⑨⑥   cannot_start 拆 deliver_failed / not_running_in_window(window_sec)；后者可翻转
  T7 ← AC⑨⑦   starting → cannot_start(not_running_in_window) → late_start → completed 四行同存（append-only）

红/绿演示（AC⑨⑨）：
  python3 tools/test-run-0475.py --red    # 把到点判决路径置为 no-op（模拟"删掉那条路径"）⇒ T2 必须变红
  python3 tools/test-run-0475.py          # 真实实现 ⇒ 全绿
用法：python3 tools/test-run-0475.py   rc 0 = 全通过
"""
import contextlib, datetime, importlib.util, io, json, os, sys, tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("rl", os.path.join(BASE, "tools", "run-layer.py"))
rl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rl)

RED = "--red" in sys.argv

LOG = []      # 账本全量行（append-only 证据：旧行永不消失）
STORE = {}    # run_id → 最新行


def iso(seconds_ago):
    return (datetime.datetime.now() - datetime.timedelta(seconds=seconds_ago)).strftime("%Y-%m-%dT%H:%M:%S")


def setup(seed_rows=(), running=False, session_running=None):
    """seed_rows: 初始账本行（按顺序 append）。running=is_running 返回值。"""
    LOG.clear(); STORE.clear()
    for r in seed_rows:
        LOG.append(dict(r)); STORE[r["run_id"]] = dict(r)
    rl.rows = lambda: {k: dict(v) for k, v in STORE.items()}
    rl.append = lambda r: (LOG.append(dict(r)), STORE.update({r["run_id"]: dict(r)}))[0]
    rl.is_running = lambda sid: running
    rl.ledger_patch = lambda *a, **k: None
    rl.attribute_token = lambda *a, **k: None
    rl.token_snapshot = lambda *a, **k: {}
    rl.sid_of = lambda ag: ("sid-x", "陈方端")
    rl.sessions = lambda: {"sid-x": {"running": bool(session_running) if session_running is not None else False}}
    # TSK-DEL-0465 起 cmd_start 改用 resolve_seat（org-query 解析）+ reconcile 里的 sessions_cached：
    #   这两个必须一起打桩，否则会真的起 subprocess（本测试把 subprocess.run 桩成抛断言）。
    rl.sessions_cached = lambda ttl=2.0: rl.sessions()
    rl.resolve_seat = lambda ag: {"clone_id": "chenfangduan", "session": "sid-x", "name": "陈方端"}
    rl.subprocess.run = lambda *a, **k: (_ for _ in ()).throw(AssertionError("T3 拒绝路径不得真的投递 prompt"))
    rl.spawn_detached = lambda *a, **k: None


ok = True


def chk(name, cond, got):
    global ok
    ok &= bool(cond)
    print(("✅" if cond else "❌") + f" {name}: {got}")


def last(run_id=None):
    rows_ = [x for x in LOG if run_id is None or x.get("run_id") == run_id]
    return rows_[-1] if rows_ else {}


class NS:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def status_of(run_id):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rl.cmd_status(NS(run_id=run_id, all=False))
    return json.loads(buf.getvalue())


# ── T2：AC⑧② 「该变却不变」 ────────────────────────────────────────────
def t2():
    dl = iso(82)   # 82 秒前就到点了（对齐现场：485503 超 SLA 82s）
    setup([{"run_id": "t2", "state": "running", "session": "sid-x", "task": "TSK-X",
            "sla_sec": 60, "started_at": iso(142), "deadline_at": dl,
            "observed_running": True}], running=True)
    before = last("t2")["state"]
    # 「零写动作」：不调 wait/settle/status，只让到点判决跑（timer 到点做的就是这个）
    r = rl.enforce_deadline("t2")
    after = last("t2")
    return (before == "running"
            and after.get("state") == "timeout"
            and after.get("timeout_kind") == "run_sla"
            and after.get("ended_at") == dl
            and after.get("ended_at") != after.get("started_at")), \
        f"before={before} after_state={after.get('state')} kind={after.get('timeout_kind')} " \
        f"ended_at={after.get('ended_at')} deadline_at={dl}"


# ── T3：AC⑦③ 任务位唯一 ──────────────────────────────────────────────
def t3():
    setup([{"run_id": "conflict-1", "state": "running", "session": "sid-x", "task": "TSK-DUP",
            "started_at": iso(30), "deadline_at": iso(-570), "observed_running": True}], running=True)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = rl.cmd_start(NS(ag="chenfangduan", task="TSK-DUP", text="x", sla=600, goal="", dry_run=False))
    out = json.loads(buf.getvalue())
    return (rc == 3 and out.get("reason") == "duplicate_task"
            and out.get("conflict_run_id") == "conflict-1"
            and out.get("conflict_state") == "running"), \
        f"rc={rc} reason={out.get('reason')} conflict_run_id={out.get('conflict_run_id')} " \
        f"conflict_state={out.get('conflict_state')}"


# ── T4：AC⑦④ duplicate_task 与 session_busy 是两个不同枚举 ────────────────
def t4():
    # a) 任务位空、席位忙 ⇒ session_busy
    setup([{"run_id": "other-1", "state": "running", "session": "sid-OTHER", "task": "TSK-OTHER",
            "started_at": iso(5), "deadline_at": iso(-595), "observed_running": True}],
          running=True, session_running=True)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc_a = rl.cmd_start(NS(ag="chenfangduan", task="TSK-NEW", text="x", sla=600, goal="", dry_run=False))
    out_a = json.loads(buf.getvalue())
    a_ok = (rc_a == 3 and out_a.get("reason") == "session_busy")
    # b) 任务位被占（且席位也忙）⇒ 必须报 duplicate_task，而不是 session_busy
    setup([{"run_id": "conflict-2", "state": "running", "session": "sid-x", "task": "TSK-DUP2",
            "started_at": iso(10), "deadline_at": iso(-590), "observed_running": True}],
          running=True, session_running=True)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc_b = rl.cmd_start(NS(ag="chenfangduan", task="TSK-DUP2", text="x", sla=600, goal="", dry_run=False))
    out_b = json.loads(buf.getvalue())
    b_ok = (rc_b == 3 and out_b.get("reason") == "duplicate_task")
    return (a_ok and b_ok and out_a.get("reason") != out_b.get("reason")), \
        f"a: reason={out_a.get('reason')} | b: reason={out_b.get('reason')} (两个枚举不同={out_a.get('reason') != out_b.get('reason')})"


# ── T5：AC⑦④⑤ state_lag ───────────────────────────────────────────────
def t5():
    setup([{"run_id": "t5", "state": "running", "session": "sid-x", "task": "TSK-X",
            "started_at": iso(120), "deadline_at": iso(-480), "observed_running": True}], running=False)
    out = status_of("t5")
    # 反例：会话确实在跑时不得误报 state_lag
    setup([{"run_id": "t5b", "state": "running", "session": "sid-x", "task": "TSK-X",
            "started_at": iso(120), "deadline_at": iso(-480), "observed_running": True}], running=True)
    out_b = status_of("t5b")
    return (out.get("state") == "running" and out.get("running_now") is False
            and out.get("state_lag") is True and bool(out.get("suggested_action"))
            and out_b.get("state_lag") is False), \
        f"lag_case: state_lag={out.get('state_lag')} action={'有' if out.get('suggested_action') else '无'} | " \
        f"真在跑: state_lag={out_b.get('state_lag')}"


# ── T6：AC⑨⑥ 两种错法拆分 + 可翻转 ───────────────────────────────────────
def t6():
    # a) deliver_failed：投递没被接受
    setup()
    rl.subprocess.run = lambda *a, **k: NS(stdout='{"ok":false,"accepted":false}', stderr="")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc_a = rl.cmd_start(NS(ag="chenfangduan", task="TSK-A", text="x", sla=600, goal="", dry_run=False))
    out_a = json.loads(buf.getvalue())
    a_ok = (rc_a == 3 and out_a.get("reason") == "deliver_failed")
    # b) not_running_in_window：受理了但 10s 内没 running（把窗口压到 0 加速）
    setup()
    rl.subprocess.run = lambda *a, **k: NS(stdout='{"ok":true,"accepted":true}', stderr="")
    _orig_wait, rl.time.sleep = rl.time.sleep, lambda s: None
    try:
        # 让 while 循环一次就退出：把 time.time 单调推进
        real_time = rl.time.time
        seq = [0.0, 100.0, 200.0]
        rl.time.time = lambda: seq.pop(0) if seq else 999.0
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc_b = rl.cmd_start(NS(ag="chenfangduan", task="TSK-B", text="x", sla=600, goal="", dry_run=False))
        out_b = json.loads(buf.getvalue())
    finally:
        rl.time.sleep = _orig_wait
        rl.time.time = real_time
    b_ok = (rc_b == 3 and out_b.get("reason") == "not_running_in_window"
            and out_b.get("window_sec") == 10
            and out_b.get("executed_after_all") is None
            and out_b.get("first_seen_running_at") is None)
    # c) 可翻转：原行保留 + 补 late_start
    rid = out_b.get("run_id")
    base = [x for x in LOG if x.get("run_id") == rid]
    rl.is_running = lambda sid: True
    ls = rl.detect_late_start(rid)
    rows_after = [x for x in LOG if x.get("run_id") == rid]
    c_ok = (ls is not None and ls.get("state") == "late_start"
            and ls.get("executed_after_all") is True and bool(ls.get("first_seen_running_at"))
            and len(rows_after) == len(base) + 1
            and any(x.get("state") == "cannot_start" and x.get("reason") == "not_running_in_window"
                    for x in rows_after))   # 原行仍在（append-only）
    return (a_ok and b_ok and c_ok), \
        f"deliver_failed={out_a.get('reason')} | not_in_window={out_b.get('reason')}/window={out_b.get('window_sec')} | " \
        f"late_start={ls.get('state') if ls else None} executed_after_all={ls.get('executed_after_all') if ls else None} " \
        f"原行保留={any(x.get('state') == 'cannot_start' for x in rows_after)} 行数{len(base)}→{len(rows_after)}"


# ── T7：AC⑨⑦ 四行同存 ─────────────────────────────────────────────────
def t7():
    rid = "t7"
    setup([
        {"run_id": rid, "state": "starting", "session": "sid-x", "task": "TSK-7",
         "started_at": iso(300), "deadline_at": iso(-300), "observed_running": False},
        {"run_id": rid, "state": "cannot_start", "reason": "not_running_in_window", "window_sec": 10,
         "session": "sid-x", "task": "TSK-7", "started_at": iso(300), "deadline_at": iso(-300),
         "observed_running": False, "executed_after_all": None, "first_seen_running_at": None},
    ])
    rl.is_running = lambda sid: True          # 后来真的跑起来了
    rl.detect_late_start(rid)
    rl.is_running = lambda sid: False         # 跑完
    # 用 settle 的完成分支收口（等价于"会话停了且观察过 running"）
    rl.session_idle_min = lambda sid: 0.0
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rl.cmd_settle(NS())
    seq = [x.get("state") for x in LOG if x.get("run_id") == rid]
    lat = last(rid)
    return (seq == ["starting", "cannot_start", "late_start", "completed"]
            and lat.get("executed_after_all") is True), \
        f"序列={seq} executed_after_all={lat.get('executed_after_all')}"


print(f"=== TSK-DEL-0475 负例回归（{'RED 模式：到点判决已置空' if RED else '正常模式'}）===")
if RED:
    # 模拟「删掉到点判决那条路径」：只保留观测者 wait 写 timeout 的旧口径
    rl.enforce_deadline = lambda run_id: None

for name, fn in (("T2 AC⑧② 零写动作·超SLA必出timeout", t2),
                 ("T3 AC⑦③ live同task第二条被拒", t3),
                 ("T4 AC⑦④ duplicate_task≠session_busy", t4),
                 ("T5 AC⑦④⑤ state_lag", t5),
                 ("T6 AC⑨⑥ 两种错法拆分+可翻转", t6),
                 ("T7 AC⑨⑦ 四行同存", t7)):
    try:
        cond, got = fn()
    except Exception as e:
        cond, got = False, f"EXC {type(e).__name__}: {e}"
    chk(name, cond, got)

if RED:
    print("结果：" + ("变红（符合预期：删掉到点判决路径后自检确实失败）" if not ok
                     else "⚠️ 仍是绿（说明该自检抓不住这条路径，判红能力不成立）"))
    sys.exit(0 if not ok else 1)

print("结果：" + ("全部通过" if ok else "有失败"))
sys.exit(0 if ok else 1)
