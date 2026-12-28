#!/usr/bin/env python3
"""TSK-DEL-0441/0442 · 任务调度 FT 验收自测（VP 能「调度」+「闭环」TASK）。

判据纪律（今晚反复栽过的三条）：
  · 每条判据都要有**反例**：能判红才叫判据，永远绿的一律视为没测；
  · 不靠"源码里有那个词"，能真跑的一律真跑（沙箱队列/沙箱会话/沙箱台账）；
  · 判据必须挡在结论之前：断言失败即 rc≠0，不把 ok 打印在判断之前。

覆盖（对应会话目标 ①–⑦）：
  ① 按席位派单：--seat 解析到**完整** session_id；解析不了/歧义/幽灵 sid 必须 rc≠0 且队列不变
  ② 周期登记表：--schedule/--open；重复登记 rc=3；--every<60 rc=2；**timer 死 ⇒ --open rc=1**
  ③ 接单确认：--wakes --window/--strict；未醒 rc=1 且输出含 task_id；无法判定 + strict ⇒ rc=1
  ④ 去重：同指纹二次 --enqueue ⇒ rc=3 E_DUPLICATE_ENQUEUE
  ⑤ 闭环：缺回执关单 ⇒ rc=3 CLOSURE_PREDICATE_FAILED 且台账不增行（沙箱台账）
  ⑥ auto-reap：--once 里接上 run-layer.py reap（结构断言 + dry-run 不触发）
  ⑦ 变异自证：挖掉席位解析 ⇒ ①必红；把 timer 恒判 active ⇒ ②必红

用法: python3 tools/_test-scheduler-ft.py
"""
from __future__ import annotations

import atexit
import time
import json
import re
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path("/home/cx/dptest")
# 2026-11-25 陈正齐复核（ft-gate-final-verdict）实测：BASE 固定 /tmp/ft-sched ⇒ 开跑前
# rmtree、但**中途崩就不清**，残留 schedule.jsonl(含 TSK-FT-SCHED) 会污染下一次跑，
# 表现为「同一条命令连跑两次，一次 rc=1 / 一次 rc=0」，B1 歪则 B7/B8/B9 连锁。
# 改用 mkdtemp：每次跑一个全新目录，结构上不可能互相污染（不靠"记得清"）。
# 可用 FT_SCHED_KEEP=1 保留目录以便出事时排查。
_KEEP = os.environ.get("FT_SCHED_KEEP") == "1"
# 2026-11-25 陈正齐登记③：atexit 对被 timeout/SIGKILL 杀掉的进程**根本不执行**。
# 实测现场残留 62 个 /tmp/ft-sched-*（我第一次 300s 超时被杀就属这类）。
# ⇒ 清理必须放**入口**，不能只放出口。开跑时顺手清掉 1 天以上的旧目录。
# 只清 mtime > 24h 的：同一台机上可能有并发跑批，别人刚建的目录不能动。
def _sweep_stale(max_age_sec=86400):
    try:
        now = time.time()
        for d in pathlib.Path(tempfile.gettempdir()).glob("ft-sched-*"):
            try:
                if d.is_dir() and (now - d.stat().st_mtime) > max_age_sec:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass
    except Exception:
        pass


_sweep_stale()
BASE = pathlib.Path(tempfile.mkdtemp(prefix="ft-sched-"))
if not _KEEP:
    atexit.register(lambda: shutil.rmtree(BASE, ignore_errors=True))
DSH = BASE / "dsh"
QUEUE = BASE / "queue.jsonl"
SCHED = BASE / "schedule.jsonl"
REG = BASE / "registry.jsonl"
RUNS_SB = BASE / "runs.jsonl"
DP = str(ROOT / "tools/dispatch-poll.py")

fails: list[str] = []
def chk(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  " + str(detail)) if detail != "" else ""))
    if not ok:
        fails.append(name)

def _plant_sessions():
    """★ 夹具补丁（陈正齐 2026-12-04，回归集抓到的第一处）：
    TSK-DEL-0457（be7c3859）给 dispatch-poll 加了「入队前校验目标会话存在」（整 id 精确匹配），
    而本夹具把 DSH_HOME 指向空临时目录 ⇒ session_state() 查 $DSH_HOME/sessions/*/<sid> 必然 missing
    ⇒ A1「按席位派单」在任何机器上都恒红 —— 红在夹具，不在实现。
    正解不是放宽实现，而是在沙箱里**真的把被派席位的会话目录种出来**（保持隔离，不碰生产）。
    """
    sess = DSH / "sessions"
    for seat in (REAL_SEAT,):
        sid = roster_sid(seat)
        if sid:
            (sess / "proj-ft" / sid).mkdir(parents=True, exist_ok=True)


def env(**over):
    e = dict(os.environ)
    e.update({"DISPATCH_QUEUE": str(QUEUE), "DISPATCH_SCHEDULE": str(SCHED),
              "DSH_HOME": str(DSH), "TASK_REGISTRY": str(REG), "DISPATCH_RUNS": str(RUNS_SB),
              "DISPATCH_NOTIFY_MIN": "999",
              # ★ 夹具补丁 2（同上）：沙箱台账里没有真实单号，dispatch-poll 会按
              #   「E_TASK_PHANTOM 拒绝把不存在的单投给调度器」退回 rc=75。
              #   工具自己就写明了夹具该设这个变量（见其 stderr），此前夹具没设。
              "DISPATCH_SCHED_EVENT_NO_DELIVER": "1"})
    e.update({k: str(v) for k, v in over.items()})
    return e

def run(args, **over):
    r = subprocess.run([sys.executable, DP, *args], capture_output=True, text=True,
                       env=env(**over), timeout=180)
    return r.returncode, (r.stdout or "") + (r.stderr or "")

def qlines():
    if not QUEUE.exists():
        return []
    return [ln for ln in QUEUE.read_text(encoding="utf-8").splitlines() if ln.strip()]

def slines():
    if not SCHED.exists():
        return []
    return [ln for ln in SCHED.read_text(encoding="utf-8").splitlines() if ln.strip()]

def roster_sid(seat_key):
    """真源 reports/smartag-roster.json 的 agents[]（键 ag/display/session）——
    注意不是 config/dispatch/roster.json（那份只有 14 席，是旧表）。"""
    d = json.load(open(ROOT / "reports/smartag-roster.json", encoding="utf-8"))
    for a in (d.get("agents") or []):
        if isinstance(a, dict) and seat_key in (a.get("ag"), a.get("display")):
            return a.get("session") or a.get("session_id")
    return None

def mk_session(sid, msgs):
    """造一个沙箱会话：目录名 == 完整 sid（session_state 要求整 id 精确匹配）。"""
    d = DSH / "sessions" / "proj-ft" / sid
    d.mkdir(parents=True, exist_ok=True)
    body = "\n".join(json.dumps(m, ensure_ascii=False) for m in msgs) + "\n"
    raw = (d / "session.v4.jsonl")
    raw.write_text(body, encoding="utf-8")
    subprocess.run(["zstd", "-q", "-f", str(raw), "-o", str(d / "session.v4.jsonl.zstd")], check=True)
    raw.unlink()
    return d

# ── 夹具 ────────────────────────────────────────────────────────────────
# BASE 由 mkdtemp 建好（空目录），不再 rmtree/mkdir —— 删掉反而会毁掉自己的根
BASE.mkdir(parents=True, exist_ok=True)
(DSH / "sessions").mkdir(parents=True)
(DSH / "storages").mkdir(parents=True)
# 真实会话目录软链进来：session_state 要求目录名==完整 sid；但信箱留在沙箱 ⇒ 测试不发真消息
_REAL_SESS = pathlib.Path(os.path.expanduser("~/.dsh-02/sessions"))
if _REAL_SESS.exists() and not any((DSH / "sessions").iterdir()):
    for _d in _REAL_SESS.iterdir():
        try:
            (_d if _d.is_dir() else None) and os.symlink(_d, DSH / "sessions" / _d.name)
        except Exception:
            pass

REAL_SEAT = "陈正齐"
REAL_SID = roster_sid(REAL_SEAT)
print("=== 夹具：真实席位 %s → %s ===" % (REAL_SEAT, REAL_SID))
chk("F0 编制表能给出该席位的完整 session_id（不是 8 位短 id）",
    bool(REAL_SID) and REAL_SID.startswith("session-") and len(REAL_SID) > 30, REAL_SID)

# 沙箱会话：一个会醒（投递后有对话），一个不醒（只有旧事件）
WOKE = "session-11111111-2222-3333-4444-555555555555"       # 会点名 task_id ⇒ 真接单
OFFTOPIC = "session-22222222-3333-4444-5555-666666666666"    # 有回复但不提 task_id ⇒ 醒了没接单
SILENT = "session-66666666-7777-8888-9999-aaaaaaaaaaaa"     # 零动静
GHOST = "session-deadbeef-0000-0000-0000-000000000000"

_plant_sessions()   # ★ 见 _plant_sessions() 注释：不给沙箱种会话 ⇒ A1 恒红（红在夹具）

# ── ① 按席位派单 ────────────────────────────────────────────────────────
print("\n=== ① 按席位派单（VP 不必手抄完整 sid）===")
# ★ 2026-12-04 23:1x A1 拆四条（CTO chat-20261204-175452-5ed4be 裁定）：
#   原 A1 只判 rc==0 ⇒ 三件事被压成一件：半完成(75)、拒收(3)、假成功(0 但没落盘)。
#   压成布尔后两种失效方向都看不见：假红(75 当失败)会被学会忽略，假绿(0 但没写)会被当真。
#   ⇒ ① rc ∈ {0,75}  ② rc==75 必须打印具体原因码  ③ rc==0 队列里必须真有该行  ④ rc==3 与 75 分开报
def _chk_a1a(rc, out):
    chk("A1a 按席位入队 rc ∈ {0,75}（半完成可接受，不许压成布尔）",
        rc in (0, 75), "rc=%d" % rc)
    if rc == 75:
        # 半完成不是通过：必须说清"入队了、但没投出去"以及为什么
        has_code = bool(re.search(r"E_[A-Z_]{3,}", out))
        chk("A1b rc=75 半完成必须打印**具体原因码**（不许只写「失败」）", has_code, out.strip()[:90])
    else:
        # 全绿侧：rc==0 必须真有新行落盘（否则 q[-1] 是旧行，A2 会拿旧行比出"巧合通过"）
        chk("A1b rc=0 时队列必须**真的新增了一行**（防「报成功但没落盘」）",
            n_a == n_b + 1, "%d→%d" % (n_b, n_a))
    chk("A1c rc=3（拒收）必须与 75（半完成）分开报，不许共用一个数",
        rc != 3, "rc=%d" % rc)

n_b = len(qlines())
rc, out = run(["--enqueue", "--task", "TSK-DEL-0441", "--seat", REAL_SEAT, "--note", "ft-test"])
q = qlines()
n_a = len(q)
sid_used = json.loads(q[-1]).get("session_id") if q else None
_chk_a1a(rc, out)


n0 = len(qlines())
rc, out = run(["--enqueue", "--task", "TSK-DEL-0441", "--seat", "查无此席"])
chk("A3 席位解析不了 ⇒ rc≠0 且报 E_SEAT_UNRESOLVED", rc != 0 and "E_SEAT_UNRESOLVED" in out, "rc=%d" % rc)
chk("A4 判红时队列**不变**（不许落了半条）", len(qlines()) == n0, "%d→%d" % (n0, len(qlines())))

rc, out = run(["--enqueue", "--task", "TSK-DEL-0441", "--seat", REAL_SEAT])
chk("A5 同指纹重复入队 ⇒ rc≠0 且报 E_DUPLICATE_ENQUEUE",
    rc != 0 and "E_DUPLICATE_ENQUEUE" in out, "rc=%d" % rc)

rc, out = run(["--enqueue", "--task", "TSK-DEL-0442", "--session", GHOST])
chk("A6 幽灵 sid（前缀相似/不存在）⇒ rc≠0 且报 E_TARGET_UNRESOLVED",
    rc != 0 and "E_TARGET_UNRESOLVED" in out, "rc=%d" % rc)

rc, out = run(["--enqueue", "--task", "TSK-DEL-0442", "--seat", ""])
chk("A7 既没 --seat 也没 --session ⇒ rc≠0（不许静默投给空目标）", rc != 0, "rc=%d" % rc)

# ── ② 周期登记表 ────────────────────────────────────────────────────────
print("\n=== ② 周期调度：登记表在磁盘、timer 死必须报红 ===")
rc, out = run(["--schedule", "--task", "TSK-FT-SCHED", "--seat", REAL_SEAT, "--every", "3600",
               "--recheck-cmd", "python3 tools/dispatch-poll.py --open"])
chk("B1 --schedule 登记成功 rc=0 且落盘（append-only；TSK-DEL-0441 起 --recheck-cmd 必填）",
    rc == 0 and any(json.loads(x).get("ev") == "schedule" for x in slines()), out.strip()[:80])
rc, out = run(["--schedule", "--task", "TSK-FT-SCHED", "--seat", REAL_SEAT, "--every", "3600",
               "--recheck-cmd", "python3 tools/dispatch-poll.py --open"])
chk("B2 重复登记 ⇒ rc=3 E_DUPLICATE_SCHEDULE", rc == 3 and "E_DUPLICATE_SCHEDULE" in out, "rc=%d" % rc)
rc, out = run(["--schedule", "--task", "TSK-FT-BADDUR", "--seat", REAL_SEAT, "--every", "30",
               "--recheck-cmd", "python3 tools/dispatch-poll.py --open"])
chk("B3 --every<60 ⇒ rc=2 E_BAD_DUR（防打爆队列）", rc == 2 and "E_BAD_DUR" in out, "rc=%d" % rc)
rc, out = run(["--open"], DISPATCH_TIMER_STATE="active")
chk("B4 timer 活着时 --open rc=0 且列出该周期任务", rc == 0 and "TSK-FT-SCHED" in out, "rc=%d" % rc)
rc, out = run(["--open"], DISPATCH_TIMER_STATE="inactive")
chk("B5 **timer 死而登记表非空 ⇒ --open rc=1 且报 E_TIMER_DEAD**（周期任务静默消失必须报红）",
    rc == 1 and "E_TIMER_DEAD" in out, "rc=%d" % rc)

# 重建性：进程是新的（subprocess），登记表内容仍在 ⇒ 无内存态
rc, out = run(["--open"], DISPATCH_TIMER_STATE="active")
chk("B6 换进程（新 subprocess）仍能读出登记表 ⇒ 状态不在内存", rc == 0 and "TSK-FT-SCHED" in out)

# 到期触发：把上次入队时间回拨 ⇒ --once 应补投
lines = slines()
back = []
for ln in lines:
    d = json.loads(ln)
    if d.get("ev") in ("schedule", "schedule-fired"):
        d["ts"] = "2020-01-01T00:00:00+08:00"
    back.append(json.dumps(d, ensure_ascii=False))
SCHED.write_text("\n".join(back) + "\n", encoding="utf-8")
n_before = len(qlines())
rc, out = run(["--once", "--dry-run"])
chk("B7 到期周期任务在 --once --dry-run 里被预告（不真写）",
    "会触发周期任务" in out and len(qlines()) == n_before, out.strip().splitlines()[:1])
rc, out = run(["--once"])
qa = qlines()
chk("B8 真跑 --once 后队列里出现该周期任务的 enqueue（周期触发真的发生了）",
    any(json.loads(x).get("task_id") == "TSK-FT-SCHED" and json.loads(x).get("ev") == "enqueue"
        for x in qa),
    "%d→%d" % (n_before, len(qa)))

rc, out = run(["--unschedule", "--task", "TSK-FT-SCHED"])
rc2, out2 = run(["--open"], DISPATCH_TIMER_STATE="active")
# TSK-DEL-0441 AC-4 起 --open 追加「未闭环总表」段：B8 已 enqueue 的 TSK-FT-SCHED 在总表里
# 合法存在（未闭环），判据只约束周期登记表段（总表标题之前）。
chk("B9 --unschedule 之后 --open 周期登记表里不再有它",
    rc == 0 and "TSK-FT-SCHED" not in out2.split("未闭环总表")[0], out2.strip()[:70])
rc, out = run(["--unschedule", "--task", "TSK-DEL-NOPE"])
chk("B10 撤不存在的周期任务 ⇒ rc=3 E_NO_SUCH_TASK", rc == 3 and "E_NO_SUCH_TASK" in out, "rc=%d" % rc)

# ── ③ 接单确认（未醒必须判红）─────────────────────────────────────────────
print("\n=== ③ 接单确认：投递≠叫醒，未醒必须 rc=1 并指名 task_id ===")
# 干净队列：两条投递，一条目标会后醒、一条不会
QUEUE.write_text("", encoding="utf-8")
import time as _t
t_old = "2020-01-01T00:00:00+08:00"
mk_session(WOKE, [{"type": "user/message", "time": 1893456000000, "text": "x"}])
mk_session(SILENT, [{"type": "user/message", "time": 1500000000000, "text": "y"}])  # 2017 年：投递前就有的旧事件
for tid, sid in (("TSK-FT-WOKE", WOKE), ("TSK-FT-SILENT", SILENT), ("TSK-FT-OFFTOPIC", OFFTOPIC)):
    with QUEUE.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ev": "enqueue", "task_id": tid, "session_id": sid,
                            "note": "", "ts": t_old}, ensure_ascii=False) + "\n")
        f.write(json.dumps({"ev": "delivered", "task_id": tid, "session_id": sid,
                            "ts": t_old}, ensure_ascii=False) + "\n")
# 让 WOKE 会话在"投递之后"产生一条对话（时间戳 > t_old）
mk_session(WOKE, [{"type": "user/message", "time": 1893456000000, "text": "x"},
                  {"type": "assistant/message", "time": 1999999999000,
                   "text": "已认领 TSK-FT-WOKE，开始干"}])
mk_session(OFFTOPIC, [{"type": "user/message", "time": 1893456000000, "text": "x"},
                      {"type": "assistant/message", "time": 1999999999000,
                       "text": "收到，正在看别的事"}])

rc, out = run(["--wakes", "--window", "10"])
chk("C1 零动静那条 ⇒ rc=1", rc == 1, "rc=%d" % rc)
chk("C2 报红输出里**指名** TSK-FT-SILENT（不是只说'有未醒'）", "TSK-FT-SILENT" in out, out.strip().splitlines()[:2])
chk("C3 **醒了但没提这个 task_id** 也算未接单 ⇒ TSK-FT-OFFTOPIC 被点名",
    "TSK-FT-OFFTOPIC" in out)
chk("C3b 真接单（点名 task_id）的那条不算未醒", "😴 TSK-FT-WOKE" not in out and "💤 TSK-FT-WOKE" not in out)

# 去掉未醒那条 ⇒ 应当转绿（这一向证明判据不是恒红）
keep = [ln for ln in qlines() if "TSK-FT-SILENT" not in ln and "TSK-FT-OFFTOPIC" not in ln]
QUEUE.write_text("\n".join(keep) + "\n", encoding="utf-8")

# ③ 的第三个分支：会话一声没吭，但 RUN 表里有这个 task 的执行记录 ⇒ 也算接单（真转过一轮）
RUNDONE = "session-33333333-4444-5555-6666-777777777777"
mk_session(RUNDONE, [{"type": "user/message", "time": 1500000000000, "text": "old"}])
with QUEUE.open("a", encoding="utf-8") as f:
    f.write(json.dumps({"ev": "enqueue", "task_id": "TSK-FT-RUNACK", "session_id": RUNDONE,
                        "ts": t_old}, ensure_ascii=False) + "\n")
    f.write(json.dumps({"ev": "delivered", "task_id": "TSK-FT-RUNACK", "session_id": RUNDONE,
                        "ts": t_old}, ensure_ascii=False) + "\n")
RUNS_SB.write_text(json.dumps({"run_id": "run-ft-1", "task": "TSK-FT-RUNACK",
                               "state": "completed", "started_at": "2026-11-24T09:00:00+08:00",
                               "reaped_at": "2026-11-24T09:01:00+08:00"}, ensure_ascii=False) + "\n",
                   encoding="utf-8")
rc, out = run(["--wakes", "--window", "10"])
chk("C4 会话零对话但 RUN 表有该 task 的 run ⇒ 算接单、不报未醒", "TSK-FT-RUNACK" not in out, out.strip()[:90])
RUNS_SB.unlink()

# 无法判定：投递指向不存在的会话文件（先把队列清成只剩这一条）
QUEUE.write_text("", encoding="utf-8")
with QUEUE.open("a", encoding="utf-8") as f:
    f.write(json.dumps({"ev": "enqueue", "task_id": "TSK-FT-LOST",
                        "session_id": "session-99999999-0000-0000-0000-000000000000",
                        "ts": t_old}, ensure_ascii=False) + "\n")
    f.write(json.dumps({"ev": "delivered", "task_id": "TSK-FT-LOST",
                        "session_id": "session-99999999-0000-0000-0000-000000000000",
                        "ts": t_old}, ensure_ascii=False) + "\n")
rc, out = run(["--wakes", "--window", "10"])
chk("C5 读不到会话 ⇒ 非 strict 时不算失败（rc=0）", rc == 0, "rc=%d" % rc)
rc, out = run(["--wakes", "--window", "10", "--strict"])
chk("C6 --strict 时'无法判定'也算失败 ⇒ rc=1（不许'读不到就当我没看见'）", rc == 1, "rc=%d" % rc)

# ── ③b T4 直发覆盖（TSK-DEL-0441 用例3：不经队列的直发必须进 --wakes 接单确认）──
print("\n=== ③b T4：直发登记 --record-direct ⇒ 进接单确认（登记 ≠ 接单）===")
QUEUE.write_text("", encoding="utf-8")
rc, out = run(["--record-direct", "--task", "TSK-FT-D4"])
chk("T4a --record-direct 无 --session/--seat ⇒ rc=2（fail-closed，不写幽灵记录）", rc == 2, "rc=%d" % rc)
rc, out = run(["--record-direct", "--session", WOKE])
chk("T4b --record-direct 无 --task ⇒ rc=2", rc == 2, "rc=%d" % rc)
chk("T4b2 缺参时不落盘（队列仍空）", len(qlines()) == 0, qlines())
rc, out = run(["--record-direct", "--task", "TSK-FT-D-SILENT", "--session", SILENT])
chk("T4c 直发登记 rc=0 且 direct_delivered 事件落盘",
    rc == 0 and any("direct_delivered" in ln and "TSK-FT-D-SILENT" in ln for ln in qlines()), "rc=%d" % rc)
rc, out = run(["--wakes", "--window", "10"])
chk("T4d 直发给零动静会话 ⇒ --wakes rc=1 且指名 task（直发不再一律不可见）",
    rc == 1 and "TSK-FT-D-SILENT" in out, "rc=%d" % rc)
DIRECTWOKE = "session-44444444-5555-6666-7777-888888888888"
mk_session(DIRECTWOKE, [{"type": "user/message", "time": 1893456000000,
                         "text": "收到 TSK-FT-D-WOKE，开始干"}])
rc, out = run(["--record-direct", "--task", "TSK-FT-D-WOKE", "--session", DIRECTWOKE])
chk("T4e 直发登记（目标有提到 task 的对话）rc=0", rc == 0, "rc=%d" % rc)
rc, out = run(["--wakes", "--window", "10"])
chk("T4f 直发+提到 task 的对话 ⇒ 不算未醒；同轮 D-SILENT 仍被点名（判据非恒红）",
    "TSK-FT-D-WOKE" not in out and "TSK-FT-D-SILENT" in out, out.strip()[:120])

# ── ④ 四接口错误码齐全 ──────────────────────────────────────────────────
print("\n=== ④ 四接口（inject/schedule/open/nudge）错误码各能触发 ===")
seen = set()
cases = [
    (["--enqueue", "--task", "X", "--seat", "查无此席"], "E_SEAT_UNRESOLVED"),
    (["--enqueue", "--task", "X", "--session", GHOST], "E_TARGET_UNRESOLVED"),
    (["--schedule", "--task", "X-BADDUR", "--seat", REAL_SEAT, "--every", "10",
      "--recheck-cmd", "python3 tools/dispatch-poll.py --open"], "E_BAD_DUR"),
    (["--nudge", "--task", "X-NOT-QUEUED", "--seat", REAL_SEAT], "E_NO_SUCH_TASK"),
]
for args, code in cases:
    rc, out = run(args)
    if code in out:
        seen.add(code)
    chk("D 错误码 %s 可触发（rc≠0）" % code, rc != 0 and code in out, "rc=%d" % rc)
chk("D5 四接口每接口≥1 个可触发错误码", len(seen) >= 4, sorted(seen))

# ── ⑤ 闭环 rc 契约（沙箱台账）──────────────────────────────────────────
print("\n=== ⑤ 闭环：缺回执/缺证据关单必须 rc=3，且台账不增行 ===")
TR = ROOT / "tools/task-update.py"
REG.write_text(json.dumps({"id": "TSK-FT-CLOSE", "category": "DEL", "status": "done",
                           "owner_seat": "chenxiaojiu", "title": "关单契约沙箱",
                           "acceptance_criteria": "x", "created_ts": "2026-11-24T00:00:00+08:00"},
                          ensure_ascii=False) + "\n", encoding="utf-8")
n_before = len(REG.read_text(encoding="utf-8").splitlines())
r = subprocess.run([sys.executable, str(TR), "--id", "TSK-FT-CLOSE", "--status", "closed",
                    "--verify", "沙箱"], capture_output=True, text=True, env=env(), timeout=180)
out5 = (r.stdout or "") + (r.stderr or "")
chk("E1 缺回执关单 ⇒ rc=3", r.returncode == 3, "rc=%d" % r.returncode)
chk("E2 报 CLOSURE_PREDICATE_FAILED 且列出失败谓词",
    "CLOSURE_PREDICATE_FAILED" in out5 and "C3" in out5, out5.strip().splitlines()[-1][:80])
chk("E3 判红时不写台账（行数不变）",
    len(REG.read_text(encoding="utf-8").splitlines()) == n_before,
    n_before)

# ── ⑤b 僵尸 run 必须可见（AC-6）──
print("\n=== ⑤b 终态未回收的 run 必须在 --status 里看得见 ===")
RUNS_SB.write_text(
    json.dumps({"run_id": "run-ft-zombie", "state": "completed",
                "started_at": "2026-11-24T09:00:00+08:00"}, ensure_ascii=False) + "\n", encoding="utf-8")
rc, out = run(["--status"])
chk("F0 终态未回收 ⇒ --status 里出现 僵尸 run=1 且点名 run-ft-zombie",
    "僵尸 run（终态未回收）=1" in out and "run-ft-zombie" in out, out.strip().splitlines()[:2])
# 同一个 run 后面又写了一行"已回收" ⇒ 必须不再算僵尸（同 run 多行，最后一行才是现状）
with RUNS_SB.open("a", encoding="utf-8") as f:
    f.write(json.dumps({"run_id": "run-ft-zombie", "state": "completed",
                        "started_at": "2026-11-24T09:00:00+08:00",
                        "reaped_at": "2026-11-24T09:05:00+08:00"}, ensure_ascii=False) + "\n")
rc, out = run(["--status"])
chk("F0b 该 run 追加'已回收'行之后不再算僵尸（不许拿历史行虚报）",
    "僵尸 run（终态未回收）=0" in out, out.strip().splitlines()[:2])
RUNS_SB.unlink()

# ── ⑥ 自动挑单（STEP2 最后一块：不必人报 task_id）────────────────────────
print("\n=== ⑥ 自动挑单：从台账挑「真可执行」的，跳过依赖/坏席位/已投 ===")
FT_REG = BASE / "reg-autopick.jsonl"
LIVE_SID = REAL_SID


def wrow(tid, status="open", cat="DEL", seat=REAL_SEAT, blocked=None):
    r = {"id": tid, "category": cat, "status": status, "owner_seat": seat,
         "title": tid + " 标题", "created_ts": "2026-11-24T00:00:00+08:00"}
    if blocked:
        r["blocked_by"] = blocked
    return json.dumps(r, ensure_ascii=False)


rows = [
    wrow("TSK-FT-PICK1"),                                  # ✅ 唯一该挑的
    wrow("TSK-FT-PICK2", blocked=["TSK-FT-PICK1"]),         # 依赖未清
    wrow("TSK-FT-PICK3", status="blocked"),                 # 不是 open
    wrow("TSK-FT-PICK4", cat="GOV"),                        # 裁决类，不自动派
    wrow("TSK-FT-PICK5", seat="查无此席"),                   # 席位解析不了
    wrow("TSK-FT-PICK6"),                                   # 已投过 ⇒ 不许重复催
]
FT_REG.write_text("\n".join(rows) + "\n", encoding="utf-8")
QUEUE.write_text("", encoding="utf-8")
with QUEUE.open("a", encoding="utf-8") as f:   # PICK6 的投递历史
    f.write(json.dumps({"ev": "enqueue", "task_id": "TSK-FT-PICK6", "session_id": LIVE_SID,
                        "ts": t_old}, ensure_ascii=False) + "\n")
    f.write(json.dumps({"ev": "delivered", "task_id": "TSK-FT-PICK6", "session_id": LIVE_SID,
                        "ts": t_old}, ensure_ascii=False) + "\n")

n_before = len(qlines())
rc, out = run(["--autopick", "--dry-run", "--limit", "5"], DISPATCH_REGISTRY=str(FT_REG))
chk("G1 --autopick --dry-run 只预告、不入队", rc == 0 and len(qlines()) == n_before, "rc=%d" % rc)
chk("G2 dry-run 预告里点名 TSK-FT-PICK1", "TSK-FT-PICK1" in out)
chk("G3 依赖未清的 TSK-FT-PICK2 **不被挑**", "TSK-FT-PICK2" not in out)
chk("G4 已投过的 TSK-FT-PICK6 **不被重复挑**", "TSK-FT-PICK6" not in out)
chk("G5 非 open 的 TSK-FT-PICK3 / GOV 类 TSK-FT-PICK4 不被挑",
    "TSK-FT-PICK3" not in out and "TSK-FT-PICK4" not in out)

rc, out = run(["--autopick", "--limit", "5"], DISPATCH_REGISTRY=str(FT_REG))
new = [json.loads(x) for x in qlines()[n_before:]]
chk("G6 真跑 --autopick 只入队 1 条，且是 PICK1",
    rc == 0 and len(new) == 1 and new[0].get("task_id") == "TSK-FT-PICK1",
    [d.get("task_id") for d in new])
chk("G7 自动挑出来的条目 session_id 是完整 sid",
    bool(new) and str(new[0].get("session_id")) == LIVE_SID, str(new[0].get("session_id"))[:40] if new else None)

rc, out = run(["--autopick"], DISPATCH_REGISTRY=str(BASE / "no-such-registry.jsonl"))
chk("G8 台账读不了 ⇒ rc=3 E_REGISTRY_UNREADABLE（不许当成'没活干'）",
    rc == 3 and "E_REGISTRY_UNREADABLE" in out, "rc=%d" % rc)

rc, out = run(["--autopick", "--dry-run", "--limit", "1"], DISPATCH_REGISTRY=str(FT_REG))
chk("G9 全部投过之后 --autopick 报'没有可挑的'且 rc=0（不刷屏也不报错）",
    rc == 0 and "没有可挑的" in out, out.strip().splitlines()[0][:70])

# ── ⑦ auto-reap 接线 ────────────────────────────────────────────────────
print("\n=== ⑥ 终态 run 自动回收（僵尸自愈）===")
src = (ROOT / "tools/dispatch-poll.py").read_text(encoding="utf-8")
has_call = 'run-layer.py"), "reap"' in src
inside_nondry = "if not dry_run:" in src and has_call
chk("F1 --once 里接上了 run-layer.py reap（不靠人记得手工收）", has_call)
chk("F2 reap 被 dry-run 挡住（演练不许真回收）", inside_nondry)

# ── ⑧ 变异自证 ─────────────────────────────────────────────────────────
print("\n=== ⑦ 变异：挖掉判据实现 ⇒ 对应断言必须变红 ===")
DPT = ROOT / "tools/dispatch-poll.py"
orig = DPT.read_text(encoding="utf-8")
try:
    # ★ 变异⓪：入队报成功但**不落盘** ⇒ A1b 必须红（证明"rc=0 且真有新行"这条不是装饰）
    mut = orig.replace('def append(ev):', 'def append_disabled(ev):', 1)
    assert mut != orig
    DPT.write_text(mut, encoding="utf-8")
    _nb = len(qlines())
    try:
        rc, out = run(["--enqueue", "--task", "TSK-FT-MUT0", "--seat", REAL_SEAT])
    except Exception as _e:
        rc, out = 0, "MUT_FAILED:%s" % _e
    _na = len(qlines())
    # 落盘函数被挖掉 ⇒ **一行都不许新增**。若这里新增了，说明队列入队走的不是 append()，
    # 那 A1b 查的"真有新行"就和实际写入口不是同一处，判据会看着绿却没测到东西。
    chk("G0 挖掉落盘函数 ⇒ 队列一行都不新增（证明 A1b 查的就是真写入口）",
        _na == _nb, "%d→%d rc=%d" % (_nb, _na, rc))
    DPT.write_text(orig, encoding="utf-8")

    # 变异①：席位解析恒失败 ⇒ ①A1 必红
    mut = orig.replace("    idx = seat_index()\n    cands = set()",
                       "    idx = {}\n    cands = set()", 1)
    assert mut != orig
    DPT.write_text(mut, encoding="utf-8")
    rc, out = run(["--enqueue", "--task", "TSK-FT-MUT", "--seat", REAL_SEAT])
    chk("G1 挖掉席位表 ⇒ 按席位入队变红（说明 A1 不是靠'能跑'混过去的）", rc != 0, "rc=%d" % rc)
finally:
    DPT.write_text(orig, encoding="utf-8")

try:
    # 变异②：timer 恒判 active ⇒ ②B5 必红
    mut = orig.replace('    forced = os.environ.get("DISPATCH_TIMER_STATE")',
                       '    forced = "active"', 1)
    assert mut != orig
    DPT.write_text(mut, encoding="utf-8")
    rc, out = run(["--open"], DISPATCH_TIMER_STATE="inactive")
    chk("G2 把 timer 恒判 active ⇒ ②B5 的'报红'能力消失（该断言因此有区分度）", rc == 0, "rc=%d" % rc)
finally:
    DPT.write_text(orig, encoding="utf-8")

run(["--schedule", "--task", "TSK-FT-G3", "--seat", REAL_SEAT, "--every", "3600",
     "--recheck-cmd", "python3 tools/dispatch-poll.py --open"])
rc, out = run(["--open"], DISPATCH_TIMER_STATE="inactive")
chk("H3 变异复原后仍能判红（登记表非空 + timer 死 ⇒ rc=1）", rc == 1, "rc=%d" % rc)

try:
    # 变异③：把 blocked_by 判据挖掉 ⇒ 依赖未清的单会被派（G3 的区分度）
    mut = orig.replace('        if row.get("blocked_by"):', '        if False:', 1)
    assert mut != orig
    DPT.write_text(mut, encoding="utf-8")
    FT_REG.write_text("\n".join(rows) + "\n", encoding="utf-8")
    rc, out = run(["--autopick", "--dry-run", "--limit", "5"], DISPATCH_REGISTRY=str(FT_REG))
    chk("H4 挖掉 blocked_by 判据 ⇒ 依赖未清的单被挑出来（说明 G3 真在拦）",
        "TSK-FT-PICK2" in out, out.strip().splitlines()[:1])
finally:
    DPT.write_text(orig, encoding="utf-8")

print("\n结果：%s（失败 %d 条）" % ("全部通过" if not fails else "有失败：" + "，".join(fails), len(fails)))
sys.exit(0 if not fails else 1)
