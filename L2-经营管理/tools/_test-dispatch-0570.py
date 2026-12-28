#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/_test-dispatch-0570.py — TSK-DEL-0570 两层修复验收套件（R-20261211 三阶自证）

两层（VP 2026-11-27：「只修 --wait 5，别的原因导致的失败仍会永久红」）：
  L1  ag-chat rc=3（not_acked，目标会话睡着）≠ 失败 ⇒ ev=waiting，
      不计 failed、不进告警、attempts 不增；目标醒来 ⇒ 下一 tick 投成。
  L2  failed 且 attempts 达 MAX_ATTEMPTS ⇒ **必须写** abandoned 终态事件（幂等），
      告警区分「还在重试」(failed) 与「已放弃」(abandoned)；人工放弃走 --give-up。
  ③ --enqueue 门禁：台账已知且 status != open ⇒ 拒入队（非台账单放行）。
  ② ACK 窗口可配 DISPATCH_ACK_WAIT（默认 5），不再硬编码。

三阶自证：
  一阶（坏实现⇒红）：把 rc==3 分支在副本上禁掉（mutation），场景 A 核心必须红
      （failed 事件 + rc=1）；真实现必须绿（waiting + rc=0）。
  二阶（修对⇒绿）：本套件全绿。
  三阶（强制真/假必须翻转判据）：FAKE_AGCHAT_CODE 强制 0（假成功⇒绿）/
      4（真失败⇒红）；--give-up 强制打在已投递卡上⇒必须红（E_ALREADY_TERMINAL）。

沙箱：mkdtemp BASE，DSH_HOME 伪造 sessions（alive/archived/missing 三种），
fake ag-chat 按 FAKE_AGCHAT_CODE 返回码并记录 argv。全程走 CLI（子进程），不 import 被测代码。

跑法：python3 tools/_test-dispatch-0570.py    （rc=0 全绿 / 1 有红）
"""

from __future__ import annotations
# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
TOOLS = os.path.dirname(os.path.abspath(__file__))
POLL_REAL = os.path.join(TOOLS, "dispatch-poll.py")
LIB_REAL = os.path.join(TOOLS, "lib-dispatch-queue.py")

SID_ALIVE = "session-1a1a1a1a-1111-2222-3333-444444444444"   # 有目录 ⇒ alive
SID_ARCH = "session-deadbeef-0000-1111-2222-333333333333"     # 8 位前缀 deadbeef 在 archived 表
SID_DEAD = "session-99999999-9999-9999-9999-999999999999"     # 无目录、未归档 ⇒ missing

FAKE_AGCHAT = '''#!/usr/bin/env python3
import json, os, sys
code = int(os.environ.get("FAKE_AGCHAT_CODE", "0"))
state = {0: "replied", 2: "acked_running", 3: "not_acked", 4: "cannot_start"}.get(code, "err")
log = os.environ.get("FAKE_AGCHAT_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps(sys.argv[2:], ensure_ascii=False) + "\\n")
print(json.dumps({"code": code, "state": state, "chat_id": "chat-fake"}))
sys.exit(code)
'''

fails = []
verdicts = {}  # 三阶自证留痕：强制真/假各自的判据结果


def chk(name, ok, detail=""):
    print(("  ✓ " if ok else "  ✗ ") + name + (("｜" + str(detail)) if (detail and not ok) else ""))
    if not ok:
        fails.append(name)
    return ok


class Sandbox:
    def __init__(self, tag):
        self.base = tempfile.mkdtemp(prefix="d0570-%s-" % tag)
        dsh = os.path.join(self.base, "dsh")
        os.makedirs(os.path.join(dsh, "sessions", "user", SID_ALIVE), exist_ok=True)
        with open(os.path.join(dsh, "workspace.json"), "w", encoding="utf-8") as f:
            json.dump({"global": {"archivedSessionIds": ["deadbeef"]}}, f)
        with open(os.path.join(self.base, "fake-agchat.py"), "w", encoding="utf-8") as f:
            f.write(FAKE_AGCHAT)
        with open(os.path.join(self.base, "triage.jsonl"), "w", encoding="utf-8") as f:
            f.write('{"sentinel": true, "task_id": "triage-sentinel"}\n')

    def env(self, extra=None):
        e = dict(os.environ)
        e.update({
            "DISPATCH_QUEUE": os.path.join(self.base, "queue.jsonl"),
            "DISPATCH_REGISTRY": os.path.join(self.base, "registry.jsonl"),
            "TASK_REGISTRY": os.path.join(self.base, "registry.jsonl"),
            "DISPATCH_SCHEDULE": os.path.join(self.base, "schedule.jsonl"),
            "DISPATCH_RUNS": os.path.join(self.base, "runs.jsonl"),
            "RUN_LAYER_RUNS": os.path.join(self.base, "runs.jsonl"),
            "DISPATCH_AGCHAT": os.path.join(self.base, "fake-agchat.py"),
            "DSH_HOME": os.path.join(self.base, "dsh"),
            "DISPATCH_VP_SESSION": "session-vpsandbox-000000001",
            "DISPATCH_TRIAGE": os.path.join(self.base, "triage.jsonl"),
            "DISPATCH_STALE_MIN": "120",
            "FAKE_AGCHAT_CODE": "0",
            "FAKE_AGCHAT_LOG": os.path.join(self.base, "agchat-argv.jsonl"),
        })
        e.pop("NO_RECEIPT_FOOTER", None)
        if extra:
            e.update(extra)
        return e

    def poll(self, args, extra=None, poll_path=None):
        return subprocess.run([sys.executable, poll_path or POLL_REAL] + args,
                              capture_output=True, text=True, env=self.env(extra), timeout=120)

    def queue_events(self):
        out = []
        p = os.path.join(self.base, "queue.jsonl")
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except Exception:
                        pass
        return out

    def task_events(self, task):
        return [e for e in self.queue_events() if e.get("task_id") == task]

    def last_task_ev(self, task):
        evs = self.task_events(task)
        return evs[-1] if evs else None

    def hash_triage(self):
        h = 0
        for ch in open(os.path.join(self.base, "triage.jsonl"), "rb").read():
            h = (h * 131 + ch) & 0xFFFFFFFF
        return h

    def last_argv(self):
        p = os.path.join(self.base, "agchat-argv.jsonl")
        if not os.path.exists(p):
            return None
        lines = [l for l in open(p, encoding="utf-8") if l.strip()]
        return json.loads(lines[-1]) if lines else None

    def cleanup(self):
        shutil.rmtree(self.base, ignore_errors=True)


def enqueue(sb, task, sid=SID_ALIVE, note="验收派单"):
    return sb.poll(["--enqueue", "--task", task, "--session", sid, "--note", note])


# ─────────────────────────────────────────────────────────────────────────────
# 场景 A（核心，L1）：睡着的席 rc=3 ⇒ waiting，不是 failed
# ─────────────────────────────────────────────────────────────────────────────
def scenario_a():
    print("场景 A：rc=3 not_acked（目标睡着）⇒ waiting，不计失败、不进告警、attempts 不增")
    sb = Sandbox("a")
    try:
        r = enqueue(sb, "T-A1")
        chk("A0 入队 rc=0", r.returncode == 0, r.stderr)
        chk("A0 队列有 1 条 enqueue", len(sb.queue_events()) == 1, sb.queue_events())

        r = sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "3"})
        last = sb.last_task_ev("T-A1")
        verdicts["A_core_green"] = (r.returncode == 0 and last and last.get("ev") == "waiting"
                                    and last.get("attempts") == 0)
        chk("A1 修对⇒绿：once rc=0（不算失败、不触发告警）", r.returncode == 0,
            "rc=%s\n%s\n%s" % (r.returncode, r.stdout, r.stderr))
        chk("A2 末事件 = waiting", last and last.get("ev") == "waiting", last)
        chk("A3 attempts=0（不消耗重试预算）", last and last.get("attempts") == 0, last)
        chk("A4 无 failed 事件", all(e.get("ev") != "failed" for e in sb.task_events("T-A1")),
            sb.task_events("T-A1"))
        chk("A5 last_error 写明 not_acked", last and "not_acked" in str(last.get("last_error")), last)

        n_before = len(sb.queue_events())
        r = sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "3"})
        chk("A6 收敛：再跑 once rc=0 且零新增事件（幂等）",
            r.returncode == 0 and len(sb.queue_events()) == n_before,
            "rc=%s lines=%d" % (r.returncode, len(sb.queue_events())))

        r = sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "0"})   # 目标"醒来"
        last = sb.last_task_ev("T-A1")
        chk("A7 目标醒来 ⇒ 下一 tick 投成 delivered", last and last.get("ev") == "delivered", last)
        verdicts["forced_true_delivered"] = last and last.get("ev") == "delivered"

        # ② ACK 窗口可配
        r = enqueue(sb, "T-A2")
        chk("F0 入队 T-A2", r.returncode == 0, r.stderr)
        r = sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "3", "DISPATCH_ACK_WAIT": "11"})
        argv = sb.last_argv()   # fake 记录的是 argv[2:]，以 --to 开头
        chk("F1 DISPATCH_ACK_WAIT=11 ⇒ ag-chat 收到 --wait 11",
            argv and argv[:argv.index("--wait") + 2] == ["--to", SID_ALIVE, "--wait", "11"], argv)
        r = enqueue(sb, "T-A3")
        sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "3"})
        argv = sb.last_argv()
        chk("F2 默认 ⇒ --wait 5（兼容旧行为）",
            argv and argv[:argv.index("--wait") + 2] == ["--to", SID_ALIVE, "--wait", "5"], argv)

        # G 不变量
        src = open(POLL_REAL, encoding="utf-8").read()
        chk("G1 MAX_ATTEMPTS 仍 = 3（不许用调大 attempts 假修）",
            re.search(r"^MAX_ATTEMPTS = 3$", src, re.M) is not None)
        chk("G2 队列无 attempts>3 的事件",
            all(int(e.get("attempts", 0)) <= 3 for e in sb.queue_events()), sb.queue_events())
        h0 = sb.hash_triage()
        enqueue(sb, "T-A4")
        sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "3"})
        chk("G3 triage 文件未被触碰（修复不绕道 triage）", sb.hash_triage() == h0)
        for e in sb.task_events("T-A4"):
            pass
        chk("G4 历史行只增不改：T-A1 的 delivered 事件仍在",
            any(e.get("ev") == "delivered" for e in sb.task_events("T-A1")))
        return True
    finally:
        sb.cleanup()


# ─────────────────────────────────────────────────────────────────────────────
# 场景 B（防伪修）：叫不动的（归档/不存在/真失败）必须红，且点名叫得出会话 id
# ─────────────────────────────────────────────────────────────────────────────
def scenario_b():
    print("场景 B：防伪修——归档/不存在/真失败(rc=4) 必须红，点名会话 id")
    sb = Sandbox("b")
    try:
        r = enqueue(sb, "T-B1", sid=SID_ARCH)
        # 2026-12-06 总裁裁 TSK-DEC-0900=C：目标不可解析/不可投递独立为 rc=10（不再与 3 混用）
        chk("B1 归档会话入队 ⇒ rc=10 + E_TARGET_UNRESOLVED + 队列未变",
            r.returncode == 10 and "E_TARGET_UNRESOLVED" in r.stderr and len(sb.queue_events()) == 0,
            "rc=%s err=%s queue=%s" % (r.returncode, r.stderr, sb.queue_events()))

        # 手工入队一条 missing sid（模拟存量坏单），once 必须判死
        q = os.path.join(sb.base, "queue.jsonl")
        with open(q, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ev": "enqueue", "task_id": "T-B2", "target_seat": "sandbox",
                                "session_id": SID_DEAD, "spec_hash": None, "note": "存量坏单",
                                "ts": datetime.now(TZ).isoformat()}, ensure_ascii=False) + "\n")
        r = sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "4"})
        last = sb.last_task_ev("T-B2")
        verdicts["forced_false_dead"] = (r.returncode == 1 and last and last.get("ev") == "dead_target")
        chk("B2 missing 会话 ⇒ once rc=1 + dead_target", r.returncode == 1 and last and last.get("ev") == "dead_target",
            "rc=%s last=%s\n%s" % (r.returncode, last, r.stdout))
        chk("B3 last_error 点名叫得出会话 id", last and SID_DEAD in str(last.get("last_error")), last)

        r = enqueue(sb, "T-B3")
        chk("B4 入队 T-B3（alive）", r.returncode == 0, r.stderr)
        r = sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "4"})
        last = sb.last_task_ev("T-B3")
        chk("B5 真失败 rc=4（叫不动）⇒ failed 且 once rc=1（告警照发）",
            last and last.get("ev") == "failed" and r.returncode == 1, "rc=%s last=%s" % (r.returncode, last))
        chk("B6 last_error 带协议码 rc=4", last and "rc=4" in str(last.get("last_error")), last)
        return True
    finally:
        sb.cleanup()


# ─────────────────────────────────────────────────────────────────────────────
# 场景 C（L2）：重试耗尽 ⇒ 必须写 abandoned；告警区分「还在重试」vs「已放弃」
# ─────────────────────────────────────────────────────────────────────────────
def scenario_c():
    print("场景 C：attempts 达上限 ⇒ 写 abandoned 终态（幂等）；--status 区分还在重试/已放弃")
    sb = Sandbox("c")
    try:
        r = enqueue(sb, "T-C1")
        chk("C0 入队 T-C1", r.returncode == 0, r.stderr)
        for i in (1, 2, 3):
            r = sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "4"})
            last = sb.last_task_ev("T-C1")
            chk("C%d 第 %d 轮失败：failed attempts=%d，rc=1（还在重试=红）" % (i, i, i),
                last and last.get("ev") == "failed" and last.get("attempts") == i and r.returncode == 1,
                "rc=%s last=%s" % (r.returncode, last))
        evs0 = sb.task_events("T-C1")
        r = sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "4"})
        evs1 = sb.task_events("T-C1")
        new = evs1[len(evs0):]
        ab = [e for e in sb.task_events("T-C1") if e.get("ev") == "abandoned"]
        chk("C4 第 4 轮：恰好写出 1 条 abandoned（不重复、不丢失）",
            r.returncode == 0 and len(new) == 1 and new[0].get("ev") == "abandoned" and len(ab) == 1,
            "rc=%s new=%s" % (r.returncode, new))
        chk("C5 abandoned 事件 attempts=3 且 last_error 说明原因",
            ab and ab[0].get("attempts") == 3 and "TSK-DEL-0570" in str(ab[0].get("last_error")), ab)
        n = len(sb.queue_events())
        r = sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "4"})
        chk("C6 第 5 轮零新增事件（幂等收敛）", r.returncode == 0 and len(sb.queue_events()) == n,
            "rc=%s delta=%d" % (r.returncode, len(sb.queue_events()) - n))

        r = sb.poll(["--status"])
        out = r.stdout
        chk("C7 折叠状态=abandoned：--status 显示 放弃(abandoned)=1", "放弃(abandoned)=1" in out, out)
        chk("C8 --status 显示 失败(failed)=0（abandoned 不读成待重试）", "失败(failed)=0" in out, out)
        chk("C9 已放弃不进告警：无 ⚠️ 行", "⚠️" not in out, out)
        r = sb.poll(["--status", "--oneline"])
        chk("C10 oneline 含 abandoned=1 且 failed=0",
            "abandoned=1" in r.stdout and "failed=0" in r.stdout, r.stdout)
        return True
    finally:
        sb.cleanup()


# ─────────────────────────────────────────────────────────────────────────────
# 场景 D：--give-up 人工放弃
# ─────────────────────────────────────────────────────────────────────────────
def scenario_d():
    print("场景 D：--give-up 人工放弃（幂等 / 拒已投 / 拒不在队 / 放弃后仍可再入队）")
    sb = Sandbox("d")
    try:
        enqueue(sb, "T-D1")
        sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "4"})   # 1 次失败
        chk("D0 T-D1 处于 failed attempts=1",
            sb.last_task_ev("T-D1") and sb.last_task_ev("T-D1").get("attempts") == 1, sb.last_task_ev("T-D1"))

        r = sb.poll(["--give-up", "--task", "T-D1"])
        chk("D1 缺 --reason ⇒ rc=2", r.returncode == 2 and "reason" in r.stderr, "rc=%s %s" % (r.returncode, r.stderr))
        r = sb.poll(["--give-up", "--task", "T-D1", "--reason", "VP 裁定放弃：需求撤销"])
        last = sb.last_task_ev("T-D1")
        chk("D2 give-up ⇒ rc=0 + abandoned 事件 + 理由落 last_error",
            r.returncode == 0 and last and last.get("ev") == "abandoned"
            and "VP 裁定放弃" in str(last.get("last_error")), "rc=%s %s %s" % (r.returncode, r.stderr, last))
        n = len(sb.queue_events())
        r = sb.poll(["--give-up", "--task", "T-D1", "--reason", "再来一次"])
        chk("D3 重复 give-up ⇒ rc=0 幂等 no-op、零新增",
            r.returncode == 0 and len(sb.queue_events()) == n, "rc=%s" % r.returncode)

        enqueue(sb, "T-D2")
        sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "0"})   # 已投递
        r = sb.poll(["--give-up", "--task", "T-D2", "--reason", "试试"])
        chk("D4 已投递卡 give-up ⇒ rc=3 E_ALREADY_TERMINAL（不得标放弃）",
            r.returncode == 3 and "E_ALREADY_TERMINAL" in r.stderr, "rc=%s %s" % (r.returncode, r.stderr))
        verdicts["forced_terminal_refused"] = r.returncode == 3 and "E_ALREADY_TERMINAL" in r.stderr

        r = sb.poll(["--give-up", "--task", "T-NOPE", "--reason", x := "x"])
        chk("D5 不在队 ⇒ rc=3 E_NOT_IN_QUEUE", r.returncode == 3 and "E_NOT_IN_QUEUE" in r.stderr,
            "rc=%s %s" % (r.returncode, r.stderr))
        r = sb.poll(["--give-up"])
        chk("D6 缺 --task ⇒ rc=2", r.returncode == 2, r.stderr)

        r = enqueue(sb, "T-D1")   # 放弃后重新入队（逃生口）
        chk("D7 放弃后重新入队 ⇒ rc=0（折叠回 queued）", r.returncode == 0, "rc=%s %s" % (r.returncode, r.stderr))
        r = sb.poll(["--give-up", "--task", "T-D1", "--reason", "再次放弃"])
        chk("D8 再入队后可再次 give-up ⇒ rc=0", r.returncode == 0, "rc=%s %s" % (r.returncode, r.stderr))
        return True
    finally:
        sb.cleanup()


# ─────────────────────────────────────────────────────────────────────────────
# 场景 E：--enqueue 台账门禁（③）
# ─────────────────────────────────────────────────────────────────────────────
def scenario_e():
    print("场景 E：台账门禁——非 open 单拒入队（非台账单放行；门禁先于目标解析）")
    sb = Sandbox("e")
    try:
        with open(os.path.join(sb.base, "registry.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "T-E-BLOCKED", "status": "blocked", "ruling": "VP：待裁决，先别派"},
                               ensure_ascii=False) + "\n")
            f.write(json.dumps({"id": "T-E-OPEN", "status": "open"}, ensure_ascii=False) + "\n")
        n0 = len(sb.queue_events())
        r = enqueue(sb, "T-E-BLOCKED")
        # 2026-12-06 rc 契约（commit ce259a82）：E_STATUS_NOT_OPEN 从杂码 3 提为独立码 13。
        # 判据跟着契约走：13 才是"卡非 open"，3 仍是"目标不可解析/重复入队"。
        chk("E1 blocked 单入队 ⇒ rc=13 E_STATUS_NOT_OPEN + 队列未变",
            r.returncode == 13 and "E_STATUS_NOT_OPEN" in r.stderr and "blocked" in r.stderr
            and len(sb.queue_events()) == n0, "rc=%s %s" % (r.returncode, r.stderr))
        r = enqueue(sb, "T-E-BLOCKED", sid=SID_ARCH)
        chk("E2 门禁先于目标解析：坏 sid 也先报 E_STATUS_NOT_OPEN",
            r.returncode == 13 and "E_STATUS_NOT_OPEN" in r.stderr, "rc=%s %s" % (r.returncode, r.stderr))
        r = enqueue(sb, "T-E-OPEN")
        chk("E3 open 单入队 ⇒ rc=0", r.returncode == 0, "rc=%s %s" % (r.returncode, r.stderr))
        r = enqueue(sb, "T-E-NOREG")
        chk("E4 非台账单放行 ⇒ rc=0", r.returncode == 0, "rc=%s %s" % (r.returncode, r.stderr))
        return True
    finally:
        sb.cleanup()


# ─────────────────────────────────────────────────────────────────────────────
# 一阶自证：坏实现（rc==3 分支被禁）⇒ 场景 A 核心必须红
# ─────────────────────────────────────────────────────────────────────────────
def scenario_mutation():
    print("一阶自证：mutation 副本（禁掉 rc==3 分支）⇒ 必须红；真实现 ⇒ 绿")
    base = tempfile.mkdtemp(prefix="d0570-mut-")
    try:
        tools = os.path.join(base, "tools")
        os.makedirs(tools)
        # 2026-12-01 22:0x 修（TSK-GRV-0360）：原来只拷 dispatch-poll.py + lib-dispatch-queue.py，
        # 但 dispatch-poll 还 import 了 usage_rc.py 等同目录模块 ⇒ 子进程 ModuleNotFoundError，
        # 「mutation 必须红」的 M1 于是恒红（红的理由是崩溃，不是被测行为）。
        # 改为：同目录所有 .py 用**软链**带过去（单一真源、不复制），只把 dispatch-poll.py
        # 换成真文件做变异体——注意软链不能被 copy 覆写，否则会写穿到生产文件上。
        _here = os.path.dirname(os.path.abspath(__file__))
        for _fn in sorted(os.listdir(_here)):
            if not _fn.endswith(".py") or _fn == "dispatch-poll.py":
                continue
            try:
                os.symlink(os.path.join(_here, _fn), os.path.join(tools, _fn))
            except OSError:
                pass
        shutil.copy(POLL_REAL, os.path.join(tools, "dispatch-poll.py"))
        p = os.path.join(tools, "dispatch-poll.py")
        src = open(p, encoding="utf-8").read()
        needle = 'elif (info or {}).get("rc") == 3:'
        chk("M0 mutation 锚点存在（恰好 1 处）", src.count(needle) == 1, src.count(needle))
        src = src.replace(needle, 'elif False and (info or {}).get("rc") == 3:')
        with open(p, "w", encoding="utf-8") as f:
            f.write(src)

        sb = Sandbox("mut")
        try:
            enqueue(sb, "T-M1")
            r = sb.poll(["--once"], extra={"FAKE_AGCHAT_CODE": "3"}, poll_path=p)
            last = sb.last_task_ev("T-M1")
            red = (r.returncode == 1 and last and last.get("ev") == "failed")
            verdicts["mutation_must_be_red"] = red
            chk("M1 坏实现⇒红：rc=1 且记成 failed（未修前正是 0566 症状）", red,
                "rc=%s last=%s\n%s" % (r.returncode, last, r.stdout))
        finally:
            sb.cleanup()
        return True
    finally:
        shutil.rmtree(base, ignore_errors=True)


def main():
    print("=" * 72)
    print("TSK-DEL-0570 两层修复验收（三阶自证）")
    print("=" * 72)
    ok_all = True
    for fn in (scenario_a, scenario_b, scenario_c, scenario_d, scenario_e, scenario_mutation):
        try:
            ok_all = fn() and ok_all
        except Exception as e:                                   # noqa: BLE001
            import traceback
            traceback.print_exc()
            chk("%s 异常" % fn.__name__, False, repr(e))
            ok_all = False

    print("-" * 72)
    print("三阶自证留痕：")
    for k, v in verdicts.items():
        print("  %-28s %s" % (k, "PASS" if v else "FAIL"))
    grade = ok_all and all(verdicts.values())
    print("-" * 72)
    if fails:
        print("GRADE: RED（%d 条红）：" % len(fails))
        for f_ in fails:
            print("  ✗ " + f_)
        return 1
    print("GRADE: GREEN（全绿，三阶自证齐）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
