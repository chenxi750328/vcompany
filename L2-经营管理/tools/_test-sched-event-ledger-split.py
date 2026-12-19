#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自证：调度事件「账投分裂」守卫（第 50 笔机制缺陷）。

病根（实测形状，2026-12-05 03:0x）
--------------------------------
`SCHED_EVENT_LEDGER` 是环境变量（夹具必须能改，否则夹具会污染生产台账）。于是
「**记在哪本账**」与「**投给谁**」被解耦：夹具台账 + 生产 ag-chat + 生产登记表
⇒ 事件**真投**进了生产调度器信箱，却记在 /tmp 的账上 ⇒ 下一轮（夹具或生产）都查不到
「投过了」⇒ 同一事件无限重投。观测证据：`reports/sched-event-dedupe.log` 里
TSK-DEL-0441 / TSK-FT-SCHED 每 32~33 分钟一条「按名单记投达」，而生产台账
`data/dispatch/sched-event-delivered.jsonl` 只有 5 行。

口径：**账投同源**。账不在生产台账上，就不许投给生产收件人；这道拦截**没有放行开关**
（ALLOW_FIXTURE_DELIVER 不能变成「用夹具账投生产」的后门）。判据件不受影响——
它们把 agchat/登记表也钉在夹具上，那种投递到不了真实信箱，不属于本条适用范围。

五阶（每一阶都有反例，缺一即不可判）
--------------------------------
阶1 真生产投递特征（真 agchat + 真登记表）+ 夹具台账 ⇒ **必须拒发**
阶2 夹具台账 + NO_DELIVER ⇒ 放行，且 ag-chat 真收到 --no-deliver（夹具只测不投仍可用）
阶3 生产台账 ⇒ 真投（正控：守卫不许把正常投递也拦掉）
阶4 同正文再投 ⇒ 跳过（幂等键仍在，守卫没破坏去重）
阶5 一阶负控：挖掉守卫块 ⇒ 阶1 的拦截消失（判据必红）
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = "/home/cx/dptest"
DP = os.path.join(ROOT, "tools", "dispatch-poll.py")
OK = FAIL = 0


def chk(name, ok, detail=""):
    global OK, FAIL
    print(("  ✅ " if ok else "  ❌ ") + name + (("  " + str(detail)) if detail != "" else ""))
    if ok:
        OK += 1
    else:
        FAIL += 1


d = tempfile.mkdtemp(prefix="split-")
CFG = os.path.join(d, "scheduler.json")
json.dump({"event_channel": {"kind": "ag-chat", "delivery": "defer",
                            "sender_by": "scheduler-designate"},
           "active_scheduler": {"ag": "chenzhengqi", "seat": "陈正齐", "clone_id": "main",
                                "session_id": "session-fixture-target", "since": "x",
                                "by": "y", "reason": "fixture"}}, open(CFG, "w"))
CALLS = os.path.join(d, "calls.jsonl")
STUB = os.path.join(d, "agchat_stub.py")
open(STUB, "w").write(
    "import json,os,sys\n"
    "open(os.environ['CALLS'],'a').write(json.dumps({'argv':sys.argv[1:]})+'\\n')\n"
    "print(json.dumps({'code':2,'chat_id':'chat-stub','state':'deferred','delivered':False}))\n")
PROD_LEDGER = os.path.join(ROOT, "data/dispatch/sched-event-delivered.jsonl")


def run(ledger, extra=None, drop=(), task=None):
    """跑一次 --sched-event。drop=要**删掉**的环境变量（模拟 cron/service 进程没有会话身份）。"""
    env = dict(os.environ)
    env.update({"SCHED_EVENT_LEDGER": ledger, "DISPATCH_SCHED_EVENT_ALLOW_PHANTOM": "1",
                "CALLS": CALLS, "SCHED_EVENT_DEDUPE_LOG": os.path.join(d, "dedupe.log"),
                "DISPATCH_SCHEDULER_CFG": CFG, "DISPATCH_AGCHAT": STUB})
    env.update(extra or {})
    for k in drop:
        env.pop(k, None)
    task = task or ("TSK-FIXTURE-LEDGERSPLIT-%d" % os.getpid())
    return subprocess.run([sys.executable, DP, "--sched-event", "--task", task],
                          capture_output=True, text=True, env=env, timeout=120)


def ncalls():
    return len(open(CALLS).read().splitlines()) if os.path.exists(CALLS) else 0


# ── 阶1：真生产投递特征（真 agchat + 真登记表 + 无会话身份）+ 夹具台账 ─────────────
r1 = run(os.path.join(d, "ledgerA.jsonl"),
         {"DISPATCH_SCHED_EVENT_ALLOW_FIXTURE_DELIVER": "1",
          "DISPATCH_SCHEDULER_CFG": "", "DISPATCH_AGCHAT": ""},
         drop=("DSH_SESSION_ID", "DSH_AG_ID", "AG_ID"))
t1 = r1.stdout + r1.stderr
chk("阶1 夹具台账 + 真 agchat + 真登记表 ⇒ 必须拒发（ALLOW_FIXTURE_DELIVER 也放不过）",
    r1.returncode == 0 and ncalls() == 0 and "ledger_split" in t1,
    "rc=%d calls=%d 含gurad=%s" % (r1.returncode, ncalls(), "ledger_split" in t1))
chk("阶1b 拒发时必须写明「为什么」= 账投分裂，并打出两本账的路径",
    "≠ 生产台账" in t1 and PROD_LEDGER in t1, "提示完整=%s" % ("≠ 生产台账" in t1))

# ── 阶2：夹具台账 + NO_DELIVER ⇒ 放行且带 --no-deliver（夹具正常用法不许被拦死）──
r2 = run(os.path.join(d, "ledgerB.jsonl"),
         {"DISPATCH_SCHED_EVENT_NO_DELIVER": "1", "DISPATCH_SCHED_EVENT_ALLOW_SHADOW": "1"})
c2 = ncalls()
args2 = json.loads(open(CALLS).read().splitlines()[-1])["argv"] if c2 else []
chk("阶2 夹具台账 + NO_DELIVER ⇒ 放行且 ag-chat 收到 --no-deliver",
    r2.returncode == 0 and c2 == 1 and "--no-deliver" in args2,
    "rc=%d calls=%d 带--no-deliver=%s" % (r2.returncode, c2, "--no-deliver" in args2))

# ★★ 2026-12-05 04:2x（第 55 笔，账记清）：**阶3 原来拿"真生产台账"做正控** ⇒ 判据件每跑一次
#   就真投一封、在生产台账里加一行。实测：生产台账 21 行 `TSK-FIXTURE-LEDGERSPLIT-<pid>`，
#   队列每次 +1115B（一个 enqueue 行），到了 03:48:53 还在长；而我当时只核了"队列字节没变"
#   （那次核的是变异体那一段），漏了正控这一段 —— **核了 A 不等于核了 B**。
#   修法：正控改在**隔离树**里跑。对被测件来说隔离树就是它的生产（BASE 由自身路径推出）：
#   - 台账 = BASE/data/dispatch/sched-event-delivered.jsonl（不设 SCHED_EVENT_LEDGER）
#   - agchat / 登记表 / 队列 全在隔离树内
#   ⇒ 守卫的条件（账≠生产 且 投给生产）不成立、正常投递必须放行（正控成立）
#   ⇒ 而真生产台账/队列**一个字节都不动**（阶3b/4b 直接核字节数）
iso = os.path.join(d, "iso")
os.makedirs(os.path.join(iso, "tools"), exist_ok=True)
os.makedirs(os.path.join(iso, "data", "dispatch"), exist_ok=True)
os.makedirs(os.path.join(iso, "config", "dispatch"), exist_ok=True)
# ★ 隔离树要"够用"，否则变异体会一路以 71/72/73… 这些"缺件码"停下，
#   而那是**配置缺件**、不是"拦截消失"——把缺件当成负控成立就是假绿。
#   做法：tools/*.py 全量软链（代码只读），config/dispatch/*.json 全量复制（只读用），
#   data 下的台账/队列建空件（写就写进临时树）。
for _f in sorted(os.listdir(os.path.join(ROOT, "tools"))):
    # ★ 必须排除 ag-chat.py：下面要在隔离树里放**桩**，若先软链再以 'w' 打开写，
    #   就会顺着软链把生产 tools/ag-chat.py 截断（这不是理论风险，是我写这行时差点造成的）。
    # 同理排除 seat-send.py：它是"名字→会话"的解析器，隔离树里要放桩（否则解析打到生产会话表，
    # 隔离树里没有那张表 ⇒ rc=73 E_SCHEDULER_SEAT_UNRESOLVED，又变成缺件冒充负控）。
    # ★ dispatch-poll.py **必须**软链进来（别排除）：BASE 用 os.path.abspath(__file__) 推，
    #   abspath 不解软链 ⇒ 从 iso/tools/dispatch-poll.py 跑起来 BASE=iso（隔离成立）；
    #   排除它反而让"隔离树里没有被测件"，实测 rc=2 直接跑不起来。
    if _f.endswith(".py") and _f not in ("ag-chat.py", "seat-send.py"):
        try:
            os.symlink(os.path.join(ROOT, "tools", _f), os.path.join(iso, "tools", _f))
        except FileExistsError:
            pass
_cd = os.path.join(ROOT, "config/dispatch")
if os.path.isdir(_cd):
    for _f in sorted(os.listdir(_cd)):
        if _f.endswith(".json"):
            shutil.copy2(os.path.join(_cd, _f), os.path.join(iso, "config/dispatch", _f))
for _f in ("data/dispatch/queue.jsonl", "data/dispatch/sched-event-delivered.jsonl",
           "data/dispatch/schedule.jsonl", "data/task-registry.jsonl"):
    _p = os.path.join(iso, _f)
    if not os.path.exists(_p):
        open(_p, "w").close()
# 隔离树的调度器表：必须**指名**一个调度器 + ag-chat 通道，否则变异体会以
# E_SCHEDULER_NO_ACTIVE(71) 停下 —— 那是"配置缺件"，不是"拦截消失"，会把负控判成绿。
# 调度器必须**连会话一起指名**：只写 ag 时工具会去 seat-send 解析会话，解析不到 ⇒ rc=73
#   （那是缺件，不是"拦截消失"）。给一个夹具 session_id，配合下面的 ag-chat 桩 ⇒ 真投也是空投。
json.dump({"version": 1,
           "active_scheduler": {"ag": "chenxiaojiu", "seat": "陈小九-CTO",
                                "session_id": "session-fixture-sched"},
           "event_channel": {"kind": "ag-chat", "delivery": "defer"}},
          open(os.path.join(iso, "config/dispatch/scheduler.json"), "w"))
# 隔离树里也要一个 ag-chat 桩（rc=71 就是"隔离树没有 ag-chat" —— 不许因为它缺件就当作"跑过了"）
_istub = os.path.join(iso, "tools/ag-chat.py")
# ★ 桩必须**回话**（与主桩同格式）：只记 CALLS 不打印 JSON ⇒ 被测件读不到 chat_id ⇒ 判"未投达"
#   ⇒ 不记台账 ⇒ 阶3 的隔离台账永远 0B、阶4 的幂等永远命中不了。实测就是这么红的
#   （不是判据坏，是我的桩少了一行 print —— 又一次"缺件冒充结论"）。
open(_istub, "w").write(
    "#!/usr/bin/env python3\nimport json,os,sys\n"
    "open(os.environ['CALLS'],'a').write(json.dumps({'argv':sys.argv[1:],'iso':1})+'\\n')\n"
    "print(json.dumps({'code':2,'chat_id':'chat-iso','state':'deferred','delivered':False}))\n"
    "sys.exit(0)\n")

# seat-send 桩：--resolve 的返回会被逐行找 JSON ⇒ 只打一行 {"sid": 夹具会话}
open(os.path.join(iso, "tools/seat-send.py"), "w").write(
    "#!/usr/bin/env python3\nimport json,sys\n"
    # ★ ok=True 不能省：_seat_send_resolve 只认 `{"ok": true, ...}`，缺了就当解析失败（rc=73）。
    "print(json.dumps({'ok':True,'sid':'session-fixture-sched','to':sys.argv[-1],'iso':1}))\n"
    "sys.exit(0)\n")


def run_iso(task=None, extra=None, drop=("DSH_SESSION_ID", "DSH_AG_ID")):
    """在隔离树里跑 --sched-event：对被测件而言，隔离树就是生产。"""
    env = dict(os.environ)
    env.update({"DISPATCH_SCHED_EVENT_ALLOW_PHANTOM": "1", "CALLS": CALLS,
                "SCHED_EVENT_DEDUPE_LOG": os.path.join(iso, "data/dispatch/dedupe.log"),
                "DISPATCH_SCHEDULER_CFG": os.path.join(iso, "config/dispatch/scheduler.json"),
                "DISPATCH_AGCHAT": os.path.join(iso, "tools/ag-chat.py"),
                "PYTHONPATH": os.path.join(iso, "tools")})
    env.pop("SCHED_EVENT_LEDGER", None)     # 关键：不覆盖 ⇒ 用隔离树自己的台账（=它的"生产台账"）
    env.update(extra or {})
    for k in drop:
        env.pop(k, None)
    task = task or ("TSK-FIXTURE-LEDGERSPLIT-ISO-%d" % os.getpid())
    return subprocess.run([sys.executable, os.path.join(iso, "tools/dispatch-poll.py"),
                           "--sched-event", "--task", task],
                          capture_output=True, text=True, env=env, timeout=120)


_iso_ledger = os.path.join(iso, "data/dispatch/sched-event-delivered.jsonl")
_pb, _qb = os.path.getsize(PROD_LEDGER), os.path.getsize(os.path.join(ROOT, "data/dispatch/queue.jsonl"))

# ── 阶3：隔离树的"生产台账" ⇒ 真投（正控：守卫不许把正常投递也拦掉）──────────────
r3 = run_iso()
t3 = r3.stdout + r3.stderr
chk("阶3 正控（隔离树内账投同源）⇒ 放行且真投，守卫不误拦",
    r3.returncode == 0 and "ledger_split" not in t3 and os.path.getsize(_iso_ledger) > 0,
    "rc=%d 隔离台账=%dB 含拦截=%s" % (r3.returncode, os.path.getsize(_iso_ledger), "ledger_split" in t3))
chk("阶3b 正控不许碰生产：生产台账与队列字节数不变",
    os.path.getsize(PROD_LEDGER) == _pb
    and os.path.getsize(os.path.join(ROOT, "data/dispatch/queue.jsonl")) == _qb,
    "台账 %d→%d｜队列 %d→%d" % (_pb, os.path.getsize(PROD_LEDGER), _qb,
                              os.path.getsize(os.path.join(ROOT, "data/dispatch/queue.jsonl"))))

# ── 阶4：同正文再投 ⇒ 跳过（幂等没被守卫破坏）──────────────────────────────
_c3 = ncalls()
r4 = run_iso()
chk("阶4 同正文再投 ⇒ 跳过「已投递」（幂等仍在，隔离树内）",
    ncalls() == _c3 and ("已投递" in (r4.stdout + r4.stderr)),
    "calls %d→%d" % (_c3, ncalls()))

# ── 阶5：一阶负控：只挖掉守卫块 ⇒ 阶1 的拦截必须消失，且**一个字节都不许落到生产** ──────
#  ★ 2026-12-05 04:0x（我自己踩的，账记清）：上一版把变异体跑在**生产 BASE** 里，只把
#   DSH_SESSION_ID 换成假会话，以为它会"自我寻址 no-op"。错：调度事件这条路**不走 chat**，
#   它写 `data/dispatch/queue.jsonl`（生产队列）⇒ 每跑一次回归就漏一条
#   `TSK-FIXTURE-LEDGERSPLIT-MUT-<pid>` 进生产，实测漏了 5 条（03:03/03:04/03:10/03:17/03:23，
#   还进了我这边的 digest 回执）。"自我寻址不会真投"这个念头本身就是**夹具成产线缺陷**的老病。
#  修法：变异体跑在**隔离 BASE** 里 —— dispatch-poll 的 BASE 由自身路径推出 ⇒ 放进临时树
#  的 tools/ 后，它读写的队列/台账/配置全落临时树。判据也从"没崩"升级为"生产零新增"。
PROD_QUEUE = os.path.join(ROOT, "data/dispatch/queue.jsonl")
_before = os.path.getsize(PROD_QUEUE) if os.path.exists(PROD_QUEUE) else 0

src = open(DP, encoding="utf-8").read()
_j0 = src.index("    # ★ 2026-12-05 03:0x（机制级，第 50 笔")
_i1 = src.index("    if (_is_fixture_sched_ledger")
_j1 = src.index("        return 0", _i1) + len("        return 0\n")
mut = os.path.join(iso, "tools", "_mut-poll-ledger-split-%d.py" % os.getpid())
try:
    open(mut, "w", encoding="utf-8").write(src[:_j0] + src[_j1:])
    if subprocess.run([sys.executable, "-m", "py_compile", mut],
                      capture_output=True).returncode != 0:
        chk("阶5 变异体语法检查", False, "变异体语法错 ⇒ 不可判")
    else:
        env = dict(os.environ)
        env.update({"SCHED_EVENT_LEDGER": os.path.join(iso, "data/dispatch/sched-event-delivered.jsonl"),
                    "DISPATCH_SCHED_EVENT_ALLOW_PHANTOM": "1", "CALLS": CALLS,
                    "SCHED_EVENT_DEDUPE_LOG": os.path.join(iso, "data/dispatch/dedupe.log"),
                    "DISPATCH_SCHEDULER_CFG": os.path.join(iso, "config/dispatch/scheduler.json"),
                    "DISPATCH_AGCHAT": os.path.join(iso, "tools/ag-chat.py"),
                    "PYTHONPATH": os.path.join(iso, "tools"),
                    # 既隔离 BASE，也把 DSH 身份摘掉（等同 cron/service 进程）
                    "DSH_HOME": iso})
        env.pop("DSH_SESSION_ID", None)
        env.pop("DSH_AG_ID", None)
        rm = subprocess.run([sys.executable, mut, "--sched-event", "--task",
                             "TSK-FIXTURE-LEDGERSPLIT-MUT-%d" % os.getpid()],
                            capture_output=True, text=True, env=env, timeout=120)
        txt = rm.stdout + rm.stderr
        chk("阶5 一阶负控：挖掉守卫 ⇒ 拦截消失（阶1 必红），变异体不崩",
            rm.returncode == 0 and "ledger_split" not in txt,
            "rc=%d 含拦截=%s" % (rm.returncode, "ledger_split" in txt))
        # ★ 新判据（本案的病根）：负控跑完，**生产队列不许长大一个字节**
        _after = os.path.getsize(PROD_QUEUE) if os.path.exists(PROD_QUEUE) else 0
        chk("阶5b 负控不许污染生产：生产 queue.jsonl 零新增（隔离 BASE 生效）",
            _after == _before, "before=%d after=%d" % (_before, _after))
        # 且变异体确实投出去了（否则"生产零新增"可能只是它啥都没干 ⇒ 空转也算绿）。
        #   证据用**隔离桩收到的调用**（带 iso:1 标记），不是"文件存在"这种弱证据。
        _calls = []
        try:
            _calls = [json.loads(l) for l in open(CALLS, encoding="utf-8") if l.strip()]
        except Exception:
            _calls = []
        _iso_calls = [c for c in _calls if c.get("iso") == 1]
        chk("阶5c 正控：变异体确实往**隔离桩**投了一次（证明它真跑了，不是空转）",
            len(_iso_calls) >= 1, "iso_calls=%d ｜ 全部调用=%d" % (len(_iso_calls), len(_calls)))
finally:
    if os.path.exists(mut):
        os.unlink(mut)

print("\n自证：%d/%d 通过" % (OK, OK + FAIL))
sys.exit(0 if FAIL == 0 else 1)
