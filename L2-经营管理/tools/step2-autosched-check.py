#!/usr/bin/env python3
"""STEP 2 机判：自动化调度器能完成 Task 的「调度 + 闭环」。

对象不是人手一条条敲命令，而是 **timer 驱动的 poller**：`dispatch-poll.once()`。
它一轮做三件事（读代码可核）：① 周期登记表到期 ⇒ 入队 ② 终态 run 自动回收 ③ 把 queued 的派出去。

每条断言都配反例（R-20261211）：注入故障后判据必须红，否则判据本身失败。
用法：python3 tools/step2-autosched-check.py        （全绿 rc=0；有红 rc=1）
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import pathlib

BASE = pathlib.Path(__file__).resolve().parent.parent
FAIL = []


POLL_ERRORS = []          # 2026-11-25 DP：poller 抛的异常一律记下，最后统一断言（不许吞）


def _run_poll(fn, label):
    """跑一次 poller；异常**不吞**，记进 POLL_ERRORS 由 S11 统一判红。"""
    try:
        return fn()
    except Exception as e:                                      # noqa: BLE001
        POLL_ERRORS.append((label, "%s: %s" % (type(e).__name__, e)))
        return None


def chk(name, ok, detail=""):
    print("  %s %s  %s" % ("✅" if ok else "❌", name, str(detail)[:110]))
    if not ok:
        FAIL.append(name)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except SystemExit:
        pass
    return mod


dq = load("dq", BASE / "tools/lib-dispatch-queue.py")
poll = load("poll", BASE / "tools/dispatch-poll.py")
_REAL_DELIVER = poll.deliver      # 2026-11-25：后面的用例会 replace poll.deliver，
                                  # S12/S13 必须回到真派单路径，否则测的是别人的桩（假绿源头之一）

TMP = pathlib.Path(tempfile.mkdtemp(prefix="step2-"))
Q = TMP / "queue.jsonl"
SCH = TMP / "schedule.jsonl"
Q.write_text("", encoding="utf-8")

# ───────── S1 周期登记表是磁盘真源：换进程能重建 ─────────
SCH.write_text(json.dumps({"id": "SCH-T2", "task_id": "T2-1", "seat": "陈正齐",
                           "every_sec": 1800, "next_fire": "2026-01-01T00:00:00+08:00",
                           "enabled": True}, ensure_ascii=False) + "\n", encoding="utf-8")
# 真的换一个进程读：不是本进程内 write→read（陈正齐 12:57 指出的 S1 名不副实）
_r1 = subprocess.run([sys.executable, "-c",
                      "import json,sys;print(json.loads(open(sys.argv[1]).readline())['task_id'])",
                      str(SCH)], capture_output=True, text=True, timeout=60)
rebuilt = (_r1.stdout or "").strip()
chk("S1 周期登记表可被**新进程**重建（不是会话内易失状态）",
    _r1.returncode == 0 and rebuilt == "T2-1", (rebuilt, _r1.stderr.strip()[-60:]))


# S1b（判据②）：登记表是"换会话可重建"的唯一真源 ⇒ fired/skipped 行必须带 seat/sid/every_sec
# （实测旧版 STEP0-HEARTBEAT 有 18 行 seat=None：重建后不知道派给谁、多久一次）
_s1b_sched = TMP / "s1b-schedule.jsonl"
_s1b_sched.write_text(json.dumps({"ev": "schedule", "task_id": "T1B", "target_seat": "陈正齐",
                                  "session_id": "session-10bc88c7-7481-4011-b55a-c552253742f8",
                                  "every_sec": 1800, "ts": "2026-01-01T00:00:00+08:00",
                                  "note": "S1b"}, ensure_ascii=False) + "\n", encoding="utf-8")
poll.SCHEDULE = str(_s1b_sched)
poll.QUEUE = str(TMP / "s1b-queue.jsonl")
_run_poll(lambda: poll.schedule_fire(dry_run=False), 'poll.schedule_fire')
_s1b = [json.loads(l) for l in _s1b_sched.read_text(encoding="utf-8").splitlines() if l.strip()]
_s1b_f = [r for r in _s1b if r.get("ev") == "schedule-fired"]
chk("S1b 判据②：登记表行必须能重建出「派给谁/多久一次」（seat/session_id/every_sec 齐全）",
    bool(_s1b_f) and all(_s1b_f[-1].get(k) for k in ("target_seat", "session_id", "every_sec")),
    {k: _s1b_f[-1].get(k) for k in ("target_seat", "session_id", "every_sec")} if _s1b_f else "无 fired 行")

# ───────── S2 自动化派发：poller 自己挑单并落 dispatch（带 chat_id）─────────
Q.write_text(json.dumps({"ev": "enqueue", "task_id": "T2-1", "target_seat": "陈正齐",
                         "ts": "2026-01-01T00:00:00+08:00"}, ensure_ascii=False) + "\n", encoding="utf-8")
poll.QUEUE = str(Q)
poll.SCHEDULE = str(SCH)

FAKE = TMP / "fake-agchat.py"       # 假 ag-chat：走真 deliver() 的 subprocess 解析路径，只伪造"对方回执"
FAKE.write_text(
    "import json,sys\n"
    "argv=sys.argv[1:]\n"
    "txt=argv[argv.index('--text')+1] if '--text' in argv else ''\n"
    "open(r'%s','a').write(json.dumps({'argv':argv,'text':txt},ensure_ascii=False)+'\\n')\n" % (str(TMP / "fake-calls.jsonl")) +
    "rc = json.loads(open(r'%s').read()).get('rc', 2)\n"
    "print(json.dumps({'ok': rc in (0,2), 'code': rc, 'chat_id': 'chat-T2-1',"
    " 'state': {0:'replied',2:'acked_running',3:'not_acked',4:'cannot_start'}.get(rc,'?'),"
    " 'to': 'x'}))\n" % (TMP / "fake-rc.json"), encoding="utf-8")
(TMP / "fake-rc.json").write_text('{"rc": 2}', encoding="utf-8")
poll.AGCHAT = str(FAKE)
poll.session_state = lambda sid: "alive"
poll.already_delivered = lambda ev, it: False

try:
    poll.once(dry_run=False)
except Exception as e:                                          # noqa: BLE001
    print("     poller 异常：%r" % (e,))
rows = dq.read_rows(Q)
acks = [r for r in rows if r.get("ev") == "delivered" and r.get("task_id") == "T2-1"]
chk("S2 poller 自己把 queued 的单挑出来派了（不靠人指定）",
    any(r.get("ev") in ("delivered", "failed") for r in rows), [r.get("ev") for r in rows])
chk("S2 真 deliver() 解析出 chat_id + ack 并落进事件（判据③凭据；不是替换 deliver 自证）",
    bool(acks) and acks[-1].get("chat_id") == "chat-T2-1" and acks[-1].get("ack") == "acked_running",
    acks[-1] if acks else rows[-1:])

# S2b：同一真 deliver()，让对方回 rc=3（未醒）⇒ 不得写 delivered，且 last_error 保留 rc=3 凭据
# TSK-DEL-0570 ⑤（2026-11-27 VP 批准口径，覆盖 2026-11-25 旧口径"未醒⇒failed"）：
# 「叫不醒」(rc=3) ≠ 「叫不动」(rc=4)。未醒 ⇒ waiting（不计失败、不进告警），断言不变：
# 绝不冒充 delivered、凭据留在 last_error 可复核。
Q.write_text(json.dumps({"ev": "enqueue", "task_id": "T2-3", "target_seat": "陈正齐",
                         "ts": "2026-01-01T00:00:00+08:00"}, ensure_ascii=False) + "\n", encoding="utf-8")
(TMP / "fake-rc.json").write_text('{"rc": 3}', encoding="utf-8")
_run_poll(lambda: poll.once(dry_run=False), 'poll.once')
r3 = dq.read_rows(Q)
f3 = dq.fold(r3).get("T2-3", {})
chk("S2b 反例：对方未醒（rc=3）⇒ 不得记 delivered，且 last_error 带 rc=3 凭据（0570 ⑤：未醒是 waiting，不是 failed）",
    f3.get("status") != "delivered" and "rc=3" in str(f3.get("last_error")),
    (f3.get("status"), f3.get("last_error")))

# S2c：ag-chat 不可用 ⇒ 必须失败，不得用"信投进信箱"冒充接单（陈正齐抓到的真缺陷）
poll.AGCHAT = str(TMP / "nope-agchat.py")
ok_c, info_c = poll.deliver({"task_id": "T2-4", "session_id": "session-10bc88c7-7481-4011-b55a-c552253742f8",
                             "target_seat": "陈正齐"})
chk("S2c 反例：ag-chat 缺失 ⇒ deliver 返回失败（旧代码返回 ok=True/ack=unverified 冒充 ack）",
    ok_c is False and "E_NO_AGCHAT" in str(info_c.get("err")), (ok_c, info_c))

# ───────── S3 反例：投递失败 ⇒ 必须落 failed，不许当成功 ─────────
Q.write_text(json.dumps({"ev": "enqueue", "task_id": "T2-2", "target_seat": "陈正齐",
                         "ts": "2026-01-01T00:00:00+08:00"}, ensure_ascii=False) + "\n", encoding="utf-8")
poll.deliver = lambda it: (False, {"err": "rc=4 state=cannot_start"})
poll.session_state = lambda sid: "alive"
_run_poll(lambda: poll.once(dry_run=False), 'poll.once')
rows2 = dq.read_rows(Q)
f2 = dq.fold(rows2).get("T2-2", {})
chk("S3 反例：投递失败 ⇒ 该单不是 dispatched（注入故障后判据变红）",
    f2.get("status") != "dispatched", f2.get("status"))

# ───────── S4 终态 run 未回收必须在状态里可见 ─────────
rl = BASE / "data/dispatch/runs.jsonl"
last = {}
for line in rl.read_text(encoding="utf-8").splitlines() if rl.exists() else []:
    try:
        r = json.loads(line)
    except Exception:                                            # noqa: BLE001
        continue
    if r.get("run_id"):
        last[r["run_id"]] = r
undone = [r for r in last.values()
          if r.get("status") in ("completed", "failed", "timeout") and not r.get("reaped_at")]
out = subprocess.run([sys.executable, str(BASE / "tools/run-layer.py"), "status"],
                     capture_output=True, text=True, timeout=120)
blob = (out.stdout or "") + (out.stderr or "")
_j4 = None
for line in blob.splitlines():
    line = line.strip()
    if line.startswith("{") and "zombies" in line:
        try:
            _j4 = json.loads(line)
            break
        except Exception:
            continue
chk("S4 僵尸数取自 status 的**结构化字段** zombies（不再靠关键词匹配）",
    _j4 is not None and isinstance(_j4.get("zombies"), int), _j4)

# ───────── S5 反例：timer 停了必须报红 ─────────
sc = BASE / "tools/sched-health.py"
if sc.exists():
    r = subprocess.run([sys.executable, str(sc)], capture_output=True, text=True, timeout=120)
    _o5 = (r.stdout or "") + (r.stderr or "")

    def judge5(rc, out):
        """判据本体（纯函数）：RED 必须列出 [红]；GREEN 必须写「红 0」。"""
        return (rc == 2 and "[红]" in out) or (rc == 0 and ("红 0" in out))

    chk("S5 主判据：真实调用 sched-health 时，判红/判绿与输出内容一致", judge5(r.returncode, _o5),
        (r.returncode, "红行=%d" % _o5.count("[红]")))
    # 陈正齐 12:57 证伪：我上一版「反例」用的是同一次 r/_o5，与主判据是同一个表达式 ⇒ 零区分力。
    # 现在喂**合成输入**，让判据自己在不该过的时候红：
    chk("S5-b 反例：RED(rc=2) 但输出无 [红] ⇒ 必须判红（旧版 rc 只看范围会放过）",
        judge5(2, "") is False, judge5(2, ""))
    chk("S5-c 反例：GREEN(rc=0) 但输出写着红 3 ⇒ 必须判红",
        judge5(0, "红 3 / 黄 0") is False, judge5(0, "红 3 / 黄 0"))
    chk("S5-d 锚点：合法输入必须判绿（判据不是恒假）",
        judge5(2, "1. [红] X") is True and judge5(0, "红 0 / 黄 2") is True, True)

# ───────── S6 反例（判据②）：timer 停了必须报红 ─────────
_env = dict(os.environ)
_env["DISPATCH_TIMER_UNIT"] = "dptest-nonexistent-zzz.timer"     # 不碰生产 timer，只把判据指向不存在的单元
r6 = subprocess.run([sys.executable, str(BASE / "tools/dispatch-poll.py"), "--open"],
                    capture_output=True, text=True, timeout=180, env=_env)
_blob6 = (r6.stdout or "") + (r6.stderr or "")
chk("S6 反例（判据②）：timer 不在 ⇒ rc≠0 且输出 E_TIMER_DEAD",
    r6.returncode != 0 and "E_TIMER_DEAD" in _blob6, (r6.returncode, _blob6.strip().splitlines()[-1:]))

# ───────── S7 判据⑥：僵尸可见 + 自动回收真发生 ─────────
RUNS = TMP / "runs.jsonl"
RUNS.write_text(json.dumps({"run_id": "RUN-Z1", "ag": "chenzhengqi", "task": "T-Z1",
                            "state": "completed", "started_at": "2026-01-01T00:00:00+08:00",
                            "finished_at": "2026-01-01T00:05:00+08:00"}, ensure_ascii=False) + "\n",
                encoding="utf-8")
_env2 = dict(os.environ); _env2["RUN_LAYER_RUNS"] = str(RUNS)
r7 = subprocess.run([sys.executable, str(BASE / "tools/run-layer.py"), "status"],
                    capture_output=True, text=True, timeout=180, env=_env2)
_b7 = (r7.stdout or "") + (r7.stderr or "")
chk("S7 判据⑥：未回收的终态 run 在 status 里可见（zombies≥1，不是黑箱）",
    '"zombies": 1' in _b7.replace('"zombies":1', '"zombies": 1'), _b7.strip().splitlines()[:1])
r8 = subprocess.run([sys.executable, str(BASE / "tools/run-layer.py"), "reap"],
                    capture_output=True, text=True, timeout=180, env=_env2)
_b8 = (r8.stdout or "") + (r8.stderr or "")
_reaped = [json.loads(l) for l in RUNS.read_text(encoding="utf-8").splitlines() if l.strip()]
chk("S7 判据⑥：reap 真的写了 reaped_at（自动回收，不靠人肉）",
    bool(_reaped) and bool(_reaped[-1].get("reaped_at")), _b8.strip().splitlines()[:1])


# ───────── S8/S9 补复核人点名的两条生产路径（原来被桩挡住、没有断言）─────────
SID = "session-10bc88c7-7481-4011-b55a-c552253742f8"
Q.write_text(json.dumps({"ev": "enqueue", "task_id": "T2-5", "target_seat": "陈正齐",
                         "session_id": SID, "ts": "2026-01-01T00:00:00+08:00"},
                        ensure_ascii=False) + "\n", encoding="utf-8")
poll.QUEUE = str(Q)
poll.AGCHAT = str(TMP / "fake-agchat.py")
(TMP / "fake-rc.json").write_text('{"rc": 2}', encoding="utf-8")

poll.session_state = lambda sid: "dead"        # 目标会话死了
_run_poll(lambda: poll.once(dry_run=False), 'poll.once')
f8 = dq.fold(dq.read_rows(Q)).get("T2-5", {})
chk("S8 死目标：会话不活 ⇒ 落 dead_target 并带原因（不假装投递成功）",
    f8.get("status") == "dead_target" and "目标会话" in str(f8.get("last_error")),
    (f8.get("status"), str(f8.get("last_error"))[:40]))

poll.session_state = lambda sid: "alive"       # 会话复活
_run_poll(lambda: poll.once(dry_run=False), 'poll.once')
_r8 = dq.read_rows(Q)
chk("S8b 死目标复活 ⇒ 自动重新入队（note 含「会话已复活」，不靠人肉捞）",
    any(r.get("ev") == "enqueue" and r.get("task_id") == "T2-5" and "复活" in str(r.get("note"))
        for r in _r8), [r.get("note") for r in _r8 if r.get("task_id") == "T2-5"][-2:])

# S9 指纹幂等：already_delivered 为真时不得再投一次
Q.write_text(json.dumps({"ev": "enqueue", "task_id": "T2-6", "target_seat": "陈正齐",
                         "session_id": SID, "ts": "2026-01-01T00:00:00+08:00"},
                        ensure_ascii=False) + "\n", encoding="utf-8")
poll.QUEUE = str(Q)
called = []
_orig = poll.deliver
poll.deliver = lambda it: (called.append(it.get("task_id")) or (True, {"chat_id": "c", "ack": "x"}))
poll.already_delivered = lambda ev, it: True
_run_poll(lambda: poll.once(dry_run=False), 'poll.once')
_r9 = dq.read_rows(Q)
_d9 = [r for r in _r9 if r.get("ev") == "delivered" and r.get("task_id") == "T2-6"]
_s9 = [r for r in _r9 if r.get("ev") == "skipped" and r.get("task_id") == "T2-6"]
chk("S9 指纹幂等：已投过的单不再真投（deliver 未调用，delivered 条数不增，skipped +1）",
    not called and len(_d9) == 0 and len(_s9) == 1,
    (called, "delivered=%d" % len(_d9), "skipped=%d" % len(_s9)))
poll.deliver = _orig


# S9b（陈正齐 13:31 N6）：重新入队后连跑 3 轮，skipped 必须收敛，不能每跳追加一行
Q.write_text(json.dumps({"ev": "enqueue", "task_id": "T2-6", "target_seat": "陈正齐",
                         "session_id": SID, "ts": "2026-01-01T00:00:00+08:00"},
                        ensure_ascii=False) + "\n", encoding="utf-8")
poll.QUEUE = str(Q)
poll.already_delivered = lambda ev, it: True
poll.deliver = lambda it: (True, {"chat_id": "c", "ack": "x"})
_errs9 = []
for _ in range(3):
    try:
        poll.once(dry_run=False)
    except Exception as _e:                                    # noqa: BLE001
        # 陈正齐 13:41 抓到：上一次我把异常吞了 ⇒ poller 崩了但 S9b 仍绿（假绿）。
        # 现在异常必须被记下并被断言看见，不许静默。
        _errs9.append(repr(_e))
_r9b = dq.read_rows(Q)
_sk = [r for r in _r9b if r.get("ev") == "skipped" and r.get("task_id") == "T2-6"]
chk("S9b 反例：重新入队后连跑 3 轮 ⇒ skipped 仍只有 1 条（不收敛时这里是 3 条、5min 一跳 288 行/天）",
    len(_sk) == 1, "skipped=%d" % len(_sk))
chk("S9c 反例：连跑 3 轮 poller 不许抛异常（旧版 n_skipped_suppressed 未初始化 ⇒ UnboundLocalError，被吞后假绿）",
    not _errs9, _errs9[:2])

# ───────── S10（判据③的另一半）：派单正文必须含「怎么回执」─────────
# 总裁 2026-11-25 14:32：「陈正齐收到的信息里仍然没有含如何回执的要求」——接口走了，
# 正文没告诉他交什么/交给谁/不交会怎样。判据必须落在**真投递出去的文本**上。
def judge_receipt_text(txt, task_id):
    """纯函数：一份派单正文是否带完整回执契约（4 个锚点缺一不可）。"""
    anchors = ("回执要求", task_id, "outbox", "task-update.py")
    return all(a and a in (txt or "") for a in anchors)


_calls10 = TMP / "fake-calls.jsonl"
_texts10 = []
if _calls10.exists():
    for _l in _calls10.read_text(encoding="utf-8").splitlines():
        try:
            _c = json.loads(_l)
        except Exception:
            continue
        if "[dispatch " in (_c.get("text") or ""):
            _texts10.append(_c["text"])
def _tid_of(txt):
    """从 '[dispatch <task>] …' 前缀取 task_id（取不到返回空串）。"""
    head = (txt or "")[:200]
    if head.startswith("[dispatch ") and "]" in head:
        return head[len("[dispatch "):head.index("]")].strip()
    return ""


_missing10 = [t for t in _texts10 if not judge_receipt_text(t, _tid_of(t))]
chk("S10 判据③：真投递出去的派单正文必须含回执契约（回执要求 + task_id + outbox + task-update.py）",
    bool(_texts10) and not _missing10,
    {"n_calls": len(_texts10), "miss": len(_missing10), "sample_tid": _tid_of(_texts10[-1]) if _texts10 else None})
# 反例：去掉脚注（模拟旧版"只发 [dispatch X] note"）⇒ 判据必须红
chk("S10-b 反例：剥掉回执脚注后判据必须红（否则判据是恒真）",
    not judge_receipt_text("[dispatch T-1] 干活吧", "T-1"), "旧版正文")
chk("S10-c 反例：缺 task-update.py 锚点（只说写 outbox、不说不交会怎样）必须红",
    not judge_receipt_text("回执要求 outbox T-1", "T-1"), "半截契约")

# ───────── S11：poller 连跑全程不许抛异常（原先 6 处 try/except pass 全吞了）─────────
chk("S11 反例：本套件全程 poller 不许抛异常（旧版 6 处 except: pass 会把崩溃吞成绿）",
    not POLL_ERRORS, POLL_ERRORS[:3])

# ───────── S12：周期单撞上"目标在跑"必须记延时投递，不是故障 ─────────
# 总裁 2026-11-25 15:57 追问 STEP0 为何一直红：实测 14:40–15:29 连 6 次 not_acked，
# 目标是我自己（一整天在跑轮次，起不了新 turn）。这是"打给一个永远在忙的自己"，不是调度器坏。
_q12 = TMP / "s12-queue.jsonl"
_s12 = TMP / "s12-schedule.jsonl"
_q12.write_text(json.dumps({"ev": "enqueue", "task_id": "HB-S12", "target_seat": "陈小九-CTO",
                            "session_id": "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6",
                            "spec_hash": "cycle-1", "note": "心跳（周期触发）",
                            "ts": "2026-01-01T00:00:00+08:00"}, ensure_ascii=False) + "\n",
                encoding="utf-8")
_s12.write_text("", encoding="utf-8")
_old_q, _old_s = poll.QUEUE, poll.SCHEDULE
poll.deliver = _REAL_DELIVER
poll.QUEUE, poll.SCHEDULE = str(_q12), str(_s12)
poll.AGCHAT = str(FAKE)
(TMP / "fake-rc.json").write_text('{"rc": 3}', encoding="utf-8")
poll.session_state = lambda sid: "alive"
poll.already_delivered = lambda ev, it: False
_run_poll(lambda: poll.once(dry_run=False), "S12")
poll.QUEUE, poll.SCHEDULE = _old_q, _old_s
_r12 = [json.loads(l) for l in _q12.read_text(encoding="utf-8").splitlines() if l.strip()][-1]
# ★ 2026-12-02 02:4x：S12 原断言要求 `ev == "delivered"`，而实现已按 D-1（TSK-GRV-0354）改成
#   `ev=deferred / ack=deferred_busy / delivered_real=false` —— "信进信箱但没起 turn" 不许自称 delivered。
#   这里判**语义**而不是内部枚举名，而且比原来更严（冒充已投也要红）：
#     · 不许记 failed（周期心跳撞上"目标在跑"不是故障）
#     · 若写 delivered ⇒ delivered_real 必须为 True（否则就是冒充已投，红）
#     · 若写 deferred ⇒ ack 必须是 deferred_busy 且 delivered_real 为 False
_ev12, _ack12, _real12 = _r12.get("ev"), _r12.get("ack"), _r12.get("delivered_real")
_s12_ok = (_ev12 != "failed"
           and ((_ev12 == "delivered" and _real12 is True)
                or (_ev12 == "deferred" and _ack12 == "deferred_busy" and _real12 is False)))
chk("S12 判据③：周期单遇目标 alive 但 not_acked ⇒ 不记 failed，且不得冒充已投"
    "（delivered ⇒ delivered_real=true；deferred ⇒ ack=deferred_busy 且 delivered_real=false）",
    _s12_ok, {"ev": _ev12, "ack": _ack12, "delivered_real": _real12})
# S13（TSK-DEL-0570 ⑤，2026-11-27 VP 批准口径，取代 2026-11-25 S12 时代的旧断言）：
# 旧断言「非周期单 not_acked ⇒ failed」与 0570 卡 ⑤ 正面冲突：
#   0570 ⑤：「rc=3 不算失败：rc=3 ⇒ ev=waiting 或保持 queued，不计入 failed、不进告警；
#   只有 rc=4 cannot_start / target_unresolved 才算失败」——判据句：「叫不醒」和「叫不动」是两件事。
# 原 S13 的意图（不许把真故障说成健康）由 S13b（rc=4 ⇒ 必须红）保留；
# S13a 断言新口径：rc=3（目标睡着）⇒ waiting，不记 failed。
# S13a：非周期单 + rc=3（目标会话睡着）⇒ waiting
_q13 = TMP / "s13-queue.jsonl"
_q13.write_text(json.dumps({"ev": "enqueue", "task_id": "T-S13", "target_seat": "陈正齐",
                            "session_id": "session-10bc88c7-7481-4011-b55a-c552253742f8",
                            "spec_hash": "manual", "note": "普通派单",
                            "ts": "2026-01-01T00:00:00+08:00"}, ensure_ascii=False) + "\n",
                encoding="utf-8")
poll.deliver = _REAL_DELIVER
poll.QUEUE, poll.SCHEDULE = str(_q13), str(TMP / "s13-schedule.jsonl")
(TMP / "s13-schedule.jsonl").write_text("", encoding="utf-8")
(TMP / "fake-rc.json").write_text('{"rc": 3}', encoding="utf-8")
_run_poll(lambda: poll.once(dry_run=False), "S13a")
poll.QUEUE, poll.SCHEDULE = _old_q, _old_s
_r13a = [json.loads(l) for l in _q13.read_text(encoding="utf-8").splitlines() if l.strip()][-1]
chk("S13a：非周期单 + 目标睡着（rc=3）⇒ waiting（0570 ①：叫不醒不是叫不动，不记 failed）",
    _r13a.get("ev") == "waiting", {"ev": _r13a.get("ev"), "err": _r13a.get("last_error")})
# S13b：非周期单 + rc=4（真故障：叫不动）⇒ 必须仍记 failed（保留原 S13 反例意图）
_q13b = TMP / "s13b-queue.jsonl"
_q13b.write_text(json.dumps({"ev": "enqueue", "task_id": "T-S13B", "target_seat": "陈正齐",
                             "session_id": "session-10bc88c7-7481-4011-b55a-c552253742f8",
                             "spec_hash": "manual", "note": "普通派单",
                             "ts": "2026-01-01T00:00:00+08:00"}, ensure_ascii=False) + "\n",
                encoding="utf-8")
poll.QUEUE, poll.SCHEDULE = str(_q13b), str(TMP / "s13b-schedule.jsonl")
(TMP / "s13b-schedule.jsonl").write_text("", encoding="utf-8")
(TMP / "fake-rc.json").write_text('{"rc": 4}', encoding="utf-8")
_run_poll(lambda: poll.once(dry_run=False), "S13b")
poll.QUEUE, poll.SCHEDULE = _old_q, _old_s
_r13b = [json.loads(l) for l in _q13b.read_text(encoding="utf-8").splitlines() if l.strip()][-1]
chk("S13b 反例：非周期单 + 真故障（rc=4 cannot_start）⇒ 必须记 failed（不许把真故障说成健康）",
    _r13b.get("ev") == "failed", {"ev": _r13b.get("ev"), "err": _r13b.get("last_error")})

print("\n结果：%s（失败 %d 条）" % ("全部通过" if not FAIL else "有红", len(FAIL)))
sys.exit(0 if not FAIL else 1)
