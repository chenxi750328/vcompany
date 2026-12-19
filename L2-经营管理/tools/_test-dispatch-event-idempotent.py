#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""调度事件「投递幂等」判据 —— CTO chat-20261204-180119-257d97 要的三条 + 自证。

缺陷（CTO 实测，我复核）：
  2026-12-04 17:50–18:01 同一封 `[调度事件]` 投了 3~4 次（TSK-DEL-0441 四次、TSK-FT-SCHED 三次），
  内容哈希逐字相同（`0d9a0e05…` / `763aa7…`），只有 chat_id 的**时间前缀**不同。
  根因不是"ag-chat 去重坏了"：去重窗口 `DEDUP_WINDOW_SEC=60`（tools/ag-chat.py:133），
  而实测间隔 106s / 451s / 89s **全部超出窗口** ⇒ 每次都被判成新事件。
  ⇒ 光靠内容去重挡不住跨轮重投，必须有**落盘的已投递集合**（本轮加的就是它）。

判据（必须能红）：
  ① 同 (task, 收件席位, 触发源, 被派席位) 连投两轮 ⇒ **只真投 1 次**
  ② 换被派席位再投 ⇒ **必须真投**（别把"同单不同席"也去重掉）
  ③ 挖掉去重逻辑 ⇒ ① 必须转红（贴实跑）
  ④ 显式 `SCHED_EVENT_FORCE=1` ⇒ 放行重投（"跳过"来自去重键，不是别的东西拦住了）
  ⑤ 夹具运行（队列/台账不在生产路径）⇒ 不许向生产调度器投递

口径说明（为什么数"stub 调用次数"而不是数 chats.jsonl 行）：
  真实 ag-chat 每次投递写 **2 行**（`chat_intent` + `chat`，见 data/dispatch/chats.jsonl 同 chat_id 两行）。
  本判据用**桩 ag-chat**按同样形状写进夹具 chats.jsonl，并用 `STUB_CALLS` 数"投递次数" ——
  这样判据能在生产的投递面之外跑，又保留了 chats.jsonl 的行数证据（N 次投递 = 2N 行）。
  桩是测试注入缝 `DISPATCH_AGCHAT`（既有），不是给被测代码开后门。

rc: 0 全过 ｜ 1 有失败 ｜ 2 环境不可判（不许记绿）
"""
import hashlib
import json
import re
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POLL = os.path.join(REPO, "tools", "dispatch-poll.py")
DESIGNATE = os.path.join(REPO, "tools", "scheduler-designate.py")
TASK = "TASK-IDEM-0001"

STUB = r'''#!/usr/bin/env python3
import json, os, sys, time
calls = os.environ["STUB_CALLS"]
store = os.environ["STUB_STORE"]
argv = sys.argv[1:]
to = ""
for i, a in enumerate(argv):
    if a == "--to" and i + 1 < len(argv):
        to = argv[i + 1]
text = ""
for i, a in enumerate(argv):
    if a == "--text" and i + 1 < len(argv):
        text = argv[i + 1]
n = 0
try:
    n = sum(1 for ln in open(calls, encoding="utf-8") if ln.strip())
except FileNotFoundError:
    n = 0
cid = "chat-stub-%04d-abcdef" % (n + 1)
with open(calls, "a", encoding="utf-8") as f:
    f.write(json.dumps({"to": to, "cid": cid, "text_sha1": __import__("hashlib").sha1(
        text.encode("utf-8")).hexdigest()[:8]}, ensure_ascii=False) + "\n")
# 按真 ag-chat 的形状写 2 行/次：intent + chat
with open(store, "a", encoding="utf-8") as f:
    f.write(json.dumps({"chat_id": cid, "type": "chat_intent", "to": to,
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False) + "\n")
    f.write(json.dumps({"chat_id": cid, "type": "chat", "to": to, "state": "deferred",
                        "hash": __import__("hashlib").sha256(text.encode("utf-8")).hexdigest()[:16],
                        "sent_ts": time.time()}, ensure_ascii=False) + "\n")
_code = int(os.environ.get("STUB_CODE", "2"))
# ★ 2026-12-04 21:0x（陈方思 chat-20261204-203205 ④/④b）：rc=3 这一格里**两个语义相反的 state**
#   —— acked_other（信箱收到了）与 not_acked（没接单/投递丢了）——它们折叠在同一个码上。
#   只桩 rc 的夹具永远分不出这两者 ⇒ 必须能注入 state。STUB_STATE=none 表示"响应里没有 state 键"。
_state = os.environ.get("STUB_STATE", "acked_other" if _code == 3 else "deferred")
_info = {"ok": True, "code": _code, "chat_id": cid}
if _state != "none":
    _info["state"] = _state
_dlv = os.environ.get("STUB_DELIVERED")          # "true"/"false"/未设=响应里没有该键
if _dlv is not None:
    _info["delivered"] = (_dlv == "true")
print(json.dumps(_info))
'''

HARNESS = r'''
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("dp", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
SID = sys.argv[5] if len(sys.argv) > 5 else "session-stub-0001"
route = {"seat": "陈小九-CTO", "ag": "chenxiaojiu", "session_id": SID,
         "source": "fixture", "delivery": "defer", "by": "陈方端"}
rounds = int(sys.argv[2]); seat = sys.argv[3]
codes = []
for _ in range(rounds):
    TRIG = sys.argv[6] if len(sys.argv) > 6 else "dispatch-poll --enqueue"
    codes.append(m.emit_scheduler_event(sys.argv[4], trigger=TRIG,
                                        route=route, target_seat=seat))
print(json.dumps({"codes": codes}))
'''

CELLS = []


_CRASH_AT = os.environ.get("_SELFTEST_CRASH_AT")   # 三阶自证：注入崩溃，验证"崩了也给结论"


def _dep_fp():
    """本件依赖的**外部件指纹**：红的时候要能看出"是我的断言错了"还是"被依赖的那行变了"。

    ★ 2026-12-05 04:0x（陈方思 chat-20261205-0400 §五）：03:01 那次 24 红不是回归，是别的会话
      正在改 dispatch-poll。结论行旁边印指纹，红就能指向变化源，而不是只能催人重跑。
    """
    out = []
    for rel in ("tools/dispatch-poll.py", "tools/scheduler-designate.py", "tools/ag-chat.py"):
        p = os.path.join(REPO, rel)
        try:
            h = hashlib.sha256(open(p, "rb").read()).hexdigest()[:16]
        except OSError:
            h = "MISSING"
        out.append("%s=%s" % (os.path.basename(rel), h))
    # ★ algo 必须写出来（陈方思 chat-20261205-0500 §四②）：她这次是**猜对**了算法才复算成功，
    #   而"猜对的复算 ≠ 可复核"（002 那个 fps_sha16 她猜了四次都没对）。一行注释换别人不用猜。
    return " ".join(out) + "（algo=sha256(文件字节)[:16]）"


def ck(name, cond, detail=""):
    CELLS.append((bool(cond), name))
    print(f"  {'✅' if cond else '❌'} {name}" + (f"｜{detail}" if detail else ""))
    # ★ 2026-12-05 03:0x（陈方思 chat-20261205-0300 §四）：判据件的"崩"和"红"必须可区分。
    #   这里留一个可注入的崩溃点，专门给三阶自证用：跑起来的件崩了之后，结论行**仍必须**给出，
    #   并明说"未评价 ≠ 通过"。
    if _CRASH_AT and str(len(CELLS)) == str(_CRASH_AT):
        raise RuntimeError("注入崩溃（三阶自证：验证崩溃时结论行仍在）")
    return bool(cond)


def calls_of(p):
    try:
        return [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()]
    except FileNotFoundError:
        return []


def build_env(sb, extra=None):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("DISPATCH_", "TASK_REG", "SCHED_EVENT", "AG_CHAT"))}
    env.update({
        "TASK_REGISTER_ROOT": sb,
        "DISPATCH_QUEUE": os.path.join(sb, "queue.jsonl"),
        "DISPATCH_REGISTRY": os.path.join(sb, "task-registry.jsonl"),
        "TASK_REGISTRY": os.path.join(sb, "task-registry.jsonl"),
        "DISPATCH_SCHED_EVENT_ALLOW_FIXTURE_DELIVER": "1",
        "SCHED_EVENT_LEDGER": os.path.join(sb, "sched-event-delivered.jsonl"),
        "DISPATCH_AGCHAT": os.path.join(sb, "stub-ag-chat.py"),
        "AG_CHAT_STORE": os.path.join(sb, "chats.jsonl"),
        "AG_CHAT_DIGEST": os.path.join(sb, "digest.jsonl"),
        "DISPATCH_SCHEDULE": os.path.join(sb, "schedule.jsonl"),
        "DISPATCH_HEARTBEAT": os.path.join(sb, "heartbeat.jsonl"),
        "DISPATCH_TRIAGE": os.path.join(sb, "triage.jsonl"),
        "STUB_CALLS": os.path.join(sb, "calls.log"),
        "STUB_STORE": os.path.join(sb, "chats.jsonl"),
        # ★ 判据件不许往**生产留痕**里写（2026-12-04 20:2x 自查：第一版把 chat-stub 行写进了
        #   reports/sched-event-dedupe.log —— 与"夹具台账漏进生产投递"同一族错误）
        "SCHED_EVENT_DEDUPE_LOG": os.path.join(sb, "sched-event-dedupe.log"),
    })
    env.pop("SCHED_EVENT_FORCE", None)
    if extra:
        env.update(extra)
    return env


def run(poll, sb, env, rounds, seat="陈正齐", task=TASK, sid=None, trigger=None):
    argv = [sys.executable, "-c", HARNESS, poll, str(rounds), seat, task,
            sid or "", trigger or ""]
    r = subprocess.run(argv,
                       capture_output=True, text=True, env=env, timeout=180, cwd=REPO)
    return r


def fresh(sb_name, root):
    sb = os.path.join(root, sb_name)
    os.makedirs(sb, exist_ok=True)
    with open(os.path.join(sb, "stub-ag-chat.py"), "w", encoding="utf-8") as f:
        f.write(STUB)
    with open(os.path.join(sb, "task-registry.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"task_id": TASK, "status": "queued", "owner": "陈正齐"}) + "\n")
    for n in ("queue.jsonl", "chats.jsonl", "calls.log", "sched-event-delivered.jsonl"):
        open(os.path.join(sb, n), "a").close()
    return sb


def main():
    root = tempfile.mkdtemp(prefix="sched-idem-")
    ok = True
    try:
        # ── ① 同 (task,收件席,触发源,被派席) 连投两轮 ⇒ 只真投 1 次 ────────────────
        sb = fresh("c1", root)
        env = build_env(sb)
        r = run(POLL, sb, env, 2)
        calls = calls_of(os.path.join(sb, "calls.log"))
        rows = sum(1 for ln in open(os.path.join(sb, "chats.jsonl"), encoding="utf-8") if ln.strip())
        ok &= ck("① 连投两轮 ⇒ 只真投 1 次（chats.jsonl 只增 2 行 = intent+chat 一次投递）",
                 len(calls) == 1 and rows == 2,
                 f"实投={len(calls)}｜chats 行={rows}｜rc={r.returncode}")
        ok &= ck("① 第二轮明确打印「已投递，跳过」，不静默",
                 "已投递，跳过" in (r.stdout or ""), (r.stdout or "").strip().splitlines()[-1:] or "")
        ok &= ck("① 已投递集合落盘 1 行（append-only）",
                 len([x for x in open(os.path.join(sb, "sched-event-delivered.jsonl"),
                                      encoding="utf-8") if x.strip()]) == 1)

        # ── ② 换被派席位再投 ⇒ 必须真投 ────────────────────────────────────────
        r2 = run(POLL, sb, env, 1, seat="陈正齐2")     # 同 task、同收件席、同触发源，只换被派席位
        calls2 = calls_of(os.path.join(sb, "calls.log"))
        ok &= ck("② 换被派席位 ⇒ 真投（累计 2 次，不许把『同单不同席』也去重掉）",
                 len(calls2) == 2, f"实投={len(calls2)}")

        # ── 阶2 等价改动不误红：ledger 里混入别的事件，不影响本事件判定 ────────────
        sb3 = fresh("c2", root)
        env3 = build_env(sb3)
        with open(os.path.join(sb3, "sched-event-delivered.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"key": "OTHER-TASK|陈小九-CTO|dispatch-poll --enqueue|陈正齐",
                                "task": "OTHER-TASK", "ts": "2026-12-04T00:00:00"}, ensure_ascii=False) + "\n")
        run(POLL, sb3, env3, 1)
        ok &= ck("阶2 等价改动不误红：已投递集合里有别的事件 ⇒ 本事件照投",
                 len(calls_of(os.path.join(sb3, "calls.log"))) == 1)

        # ── ④ 显式 FORCE ⇒ 放行重投（证明"跳过"来自去重键本身） ─────────────────
        sb4 = fresh("c3", root)
        env4 = build_env(sb4)
        run(POLL, sb4, env4, 1)
        env4f = build_env(sb4, {"SCHED_EVENT_FORCE": "1"})
        run(POLL, sb4, env4f, 1)
        ok &= ck("④ SCHED_EVENT_FORCE=1 ⇒ 显式放行重投（临时 2 次）",
                 len(calls_of(os.path.join(sb4, "calls.log"))) == 2)

        # ── ⑥ 正文真变 ⇒ 允许再投（CTO chat-20261204-183440 判据②） ──────────
        #    幂等不能做成静音：同一键但内容换了（这里用"调度器会话 sid 变化"制造正文差异，
        #    真实现里正文含 sid），必须放行。若挡住 ⇒ 补派说明永远发不出去。
        sb7 = fresh("c6", root)
        env7 = build_env(sb7)
        run(POLL, sb7, env7, 1, sid="session-stub-AAAA")
        n_a = len(calls_of(os.path.join(sb7, "calls.log")))
        run(POLL, sb7, env7, 1, sid="session-stub-AAAA")   # 同正文再投 ⇒ 必须被挡
        n_b = len(calls_of(os.path.join(sb7, "calls.log")))
        r_c = run(POLL, sb7, env7, 1, sid="session-stub-BBBB")  # 正文变了 ⇒ 必须放行
        n_c = len(calls_of(os.path.join(sb7, "calls.log")))
        ok &= ck("⑥ 正文真变 ⇒ 允许再投（同正文仍被挡）",
                 n_a == 1 and n_b == 1 and n_c == 2,
                 f"首投={n_a}｜同正文重投={n_b}（应仍 1）｜正文变后再投={n_c}（应 2）"
                 f"｜报文含『正文变了』={'正文变了' in (r_c.stdout + r_c.stderr)}")

        # ── 一阶：挖掉去重逻辑 ⇒ ① 必须转红（改判据前先证明它真能红） ──────────────
        mut = os.path.join(REPO, "tools", "_mut-dispatch-poll-%d.py" % os.getpid())
        src = open(POLL, encoding="utf-8").read()
        # ★ 2026-12-04 20:2x：变异点改成**只关掉命中的早返回**（原来是整段切掉，
        #   连 `_new_sha` 的定义一起切走 ⇒ 变异体自己 NameError ⇒ "实际投 1 次"是崩出来的，
        #   不是去重被证明生效 —— 那是不可判当成判了）。
        anchor_mut = "        if _hit_same:\n"
        a = src.index(anchor_mut)
        mutant = src[:a] + "        if False and _hit_same:\n" + src[a + len(anchor_mut):]
        with open(mut, "w", encoding="utf-8") as f:
            f.write(mutant)
        if subprocess.run([sys.executable, "-m", "py_compile", mut], capture_output=True).returncode != 0:
            ok &= ck("一阶 变异体语法检查", False, "变异体语法错 ⇒ 不可判，不许当成『复现了』")
        else:
            sb5 = fresh("c4", root)
            env5 = build_env(sb5)
            run(mut, sb5, env5, 2)
            n5 = len(calls_of(os.path.join(sb5, "calls.log")))
            ok &= ck("一阶 挖掉去重逻辑 ⇒ ① 转红（连投两轮变 2 次，正是要被判据抓住的形状）",
                     n5 == 2, f"实际投递={n5}（期望 2）")
        os.unlink(mut)

        # ── ⑤ 夹具运行不许投给生产调度器（本轮补的那道口） ───────────────────────
        sb6 = fresh("c5", root)
        env6 = build_env(sb6)
        env6.pop("DISPATCH_SCHED_EVENT_ALLOW_FIXTURE_DELIVER", None)
        env6["TASK_REGISTER_ROOT"] = sb6
        env6["DISPATCH_QUEUE"] = os.path.join(sb6, "queue.jsonl")
        r6 = run(POLL, sb6, env6, 1)
        ok &= ck("⑤ 夹具队列/台账 ⇒ 不投（fixture-no-deliver，生产调度器收不到）",
                 len(calls_of(os.path.join(sb6, "calls.log"))) == 0,
                 f"实投={len(calls_of(os.path.join(sb6, 'calls.log')))}｜rc={r6.returncode}")
        # ── ⑫⑬ 正文变过之后不许永久免去重（第二席陈方思 chat-20261204-193330 抓到的真缺陷） ──
        #    病根：sched_ledger_hit 返回**第一条**命中 ⇒ 同键两行（旧/新 sha）时比较基准取旧值
        #    ⇒ 判"正文又变了" ⇒ 此后每轮都放行。修法：(key, 正文指纹) 二元组判重。
        sbd = fresh("c12", root)
        envd = build_env(sbd)
        def calls():
            return len(calls_of(os.path.join(sbd, "calls.log")))
        run(POLL, sbd, envd, 1, sid="session-stub-AAAA")      # A 首投
        nA1 = calls()
        run(POLL, sbd, envd, 1, sid="session-stub-BBBB")      # B（正文变）⇒ 放行
        nB1 = calls()
        run(POLL, sbd, envd, 1, sid="session-stub-BBBB")      # B 再发 ⇒ 必须跳过
        nB2 = calls()
        run(POLL, sbd, envd, 1, sid="session-stub-AAAA")      # 改回 A ⇒ A 也投过 ⇒ 必须跳过
        nA2 = calls()
        ok &= ck("⑫ 正文改成 B 投一次后，再发 B ⇒ 必须跳过（修前会重投）",
                 nA1 == 1 and nB1 == 2 and nB2 == 2,
                 f"A首投={nA1}｜B放行={nB1}（应 2）｜B再发={nB2}（应仍 2）")
        ok &= ck("⑬ 正文改回 A ⇒ 也必须跳过（判重是 (key,正文指纹)，不是『最新那份』）",
                 nA2 == 2, f"改回 A 后总投={nA2}（应仍 2）")

        # ── ⑯⑰ 生产形状（CTO chat-20261204-200346 指定）：正文每轮都变 + rc=3 也要算投达 ──
        #    为什么必须有这两格：我原 15 格全用**常量正文 + rc=2** 造夹具，
        #    而生产里 (a) 正文每轮带新轮次/新时间、(b) ag-chat 常年回 rc=3（acked_other）。
        #    ⇒ 判据形状与缺陷形状不一致，格数再多也测不到。这两格就是补那个形状。
        s16 = fresh("c16", root)
        e16 = build_env(s16)
        run(POLL, s16, e16, 1, sid="session-stub-0001",
            trigger="dispatch-poll --once（周期触发 cycle-100001）")   # 正文含 cycle-100001
        n16a = len(calls_of(os.path.join(s16, "calls.log")))
        run(POLL, s16, e16, 1, sid="session-stub-0001",
            trigger="dispatch-poll --once（周期触发 cycle-999999）")   # 正文含 cycle-999999
        n16b = len(calls_of(os.path.join(s16, "calls.log")))
        ok &= ck("⑯ 第二轮正文带**新轮次号**、且台账已入账 ⇒ 仍只投 1 次（生产形状）",
                 n16a == 1 and n16b == 1, f"首轮={n16a}｜次轮(cycle 变了)={n16b}（应仍 1）")

        s17 = fresh("c17", root)
        e17 = build_env(s17, {"STUB_CODE": "3"})          # rc=3 = acked_other：信箱收到了、确认态是别的
        run(POLL, s17, e17, 1, sid="session-stub-0001")
        n17a = len(calls_of(os.path.join(s17, "calls.log")))
        led17 = os.path.join(s17, "sched-event-delivered.jsonl")
        rows17 = [json.loads(x) for x in open(led17, encoding="utf-8") if x.strip()] \
            if os.path.exists(led17) else []
        run(POLL, s17, e17, 1, sid="session-stub-0001")
        n17b = len(calls_of(os.path.join(s17, "calls.log")))
        ok &= ck("⑰ ag-chat 回 rc=3（有 chat_id＝投达）⇒ 必须记账，第二次跳过",
                 n17a == 1 and len(rows17) == 1 and n17b == 1,
                 f"首轮投={n17a}｜台账行={len(rows17)}（应 1）｜次轮投={n17b}（应仍 1）")

        # ── ⑱⑲ 同一码两个相反语义（陈方思 chat-20261204-203205 ④/④b） ──
        #    rc=3 同时是 acked_other（信到了）和 not_acked（没接单/投递丢了）⇒ 看码必然判错。
        #    判据必须吃 state。且**保守**：state 缺失 ⇒ 按"未投达"（多投一次可被幂等键识别，
        #    错记成投达 = 该事件永久丢弃，两种错的代价不对称）。
        s18 = fresh("c18", root)
        e18 = build_env(s18, {"STUB_CODE": "3", "STUB_STATE": "not_acked"})   # 有 chat_id 但没接单
        run(POLL, s18, e18, 1, sid="session-stub-0001")
        n18a = len(calls_of(os.path.join(s18, "calls.log")))
        led18 = os.path.join(s18, "sched-event-delivered.jsonl")
        rows18 = [json.loads(x) for x in open(led18, encoding="utf-8") if x.strip()] \
            if os.path.exists(led18) else []
        run(POLL, s18, e18, 1, sid="session-stub-0001")
        n18b = len(calls_of(os.path.join(s18, "calls.log")))
        ok &= ck("⑱ rc=3 但 state=not_acked（没接单）⇒ **不许记账**，第二轮必须重投",
                 len(rows18) == 0 and n18b == 2,
                 f"台账行={len(rows18)}（应 0）｜次轮投={n18b}（应 2）")

        s19 = fresh("c19", root)
        e19 = build_env(s19, {"STUB_CODE": "3", "STUB_STATE": "none"})        # 响应里没有 state 键
        run(POLL, s19, e19, 1, sid="session-stub-0001")
        n19a = len(calls_of(os.path.join(s19, "calls.log")))
        led19 = os.path.join(s19, "sched-event-delivered.jsonl")
        rows19 = [json.loads(x) for x in open(led19, encoding="utf-8") if x.strip()] \
            if os.path.exists(led19) else []
        run(POLL, s19, e19, 1, sid="session-stub-0001")
        n19b = len(calls_of(os.path.join(s19, "calls.log")))
        ok &= ck("⑲ 响应无 state 键 ⇒ 保守按「未投达」，不记账、第二轮重投",
                 len(rows19) == 0 and n19b == 2,
                 f"台账行={len(rows19)}（应 0）｜次轮投={n19b}（应 2）")

        # ── ⑳㉑ 影子发送（2026-12-04 21:0x：生产节拍跑在 --no-deliver 环境里） ──
        #   实测生产 20:10/20:27/20:59 三轮"投递"全是影子行：不投对方信箱、不记台账 ⇒ 每轮空转。
        #   ① 生产台账+生产队列 + 影子 ⇒ 必须 fail-closed（rc=75，且没调 ag-chat）
        #   ② 尺子必须把影子行数摆出来，只有影子行时判**不可判**（否则 1.00 假绿）
        s20 = fresh("c20", root)
        env20 = dict(os.environ)
        env20.pop("TASK_REGISTRY", None)
        env20.update({"DISPATCH_REGISTRY": os.path.join(REPO, "data", "task-registry.jsonl"),
                      "DISPATCH_QUEUE": os.path.join(REPO, "data", "dispatch", "queue.jsonl"),
                      "DISPATCH_SCHED_EVENT_NO_DELIVER": "1",
                      "DISPATCH_AGCHAT": os.path.join(s20, "ag-chat-stub.py")})
        open(os.path.join(s20, "ag-chat-stub.py"), "w", encoding="utf-8").write(
            "import json,sys\nprint(json.dumps({'code':2,'chat_id':'chat-shadow','state':'deferred'}))\n")
        r20 = subprocess.run([sys.executable, POLL, "--sched-event", "--task", "TSK-DEL-0917",
                              "--note", "shadow-cell"], capture_output=True, text=True, env=env20,
                             cwd=REPO, timeout=120)
        ok &= ck("⑳ 生产件 + --no-deliver ⇒ fail-closed rc=75（不投不记账，不许静默空转）",
                 r20.returncode == 75 and "E_SHADOW_IN_PRODUCTION" in (r20.stdout + r20.stderr),
                 f"rc={r20.returncode}（应 75）")

        s21 = fresh("c21", root)
        chats21 = os.path.join(s21, "chats.jsonl")
        with open(chats21, "w", encoding="utf-8") as f:
            f.write(json.dumps({"type": "chat", "sent_at": "2026-12-05T10:00:00+08:00",
                                "send_args": {"no_deliver": True},
                                "text": "【未声明来意】[调度事件] 任务=TSK-DEL-0441｜席位=陈正齐"},
                               ensure_ascii=False) + "\n")
        r21 = subprocess.run([sys.executable, POLL, "--dup-ratio", "--dup-file", chats21,
                              "--dup-baseline", "2026-12-05T00:00:00+08:00"],
                             capture_output=True, text=True, timeout=120)
        ok &= ck("㉑ 尺子：只有影子行 ⇒ 不可判 rc=2，且明说「影子行 N 条 = 假装发」",
                 r21.returncode == 2 and "影子行" in r21.stderr and "不可判" in r21.stderr,
                 f"rc={r21.returncode}（应 2）｜stderr 含影子行={('影子行' in r21.stderr)}")

        # ── ㉒㉓ 准入名单（陈方思 2026-12-04 22:0x）：默认值方向必须指向"未投达" ──
        #   `stubbed` = 桩投递（ag-chat.py:1194 明写"桩投递"），`queued_v9` = 将来任何新状态。
        #   排除名单会把这两者默认当投达 ⇒ 永久丢事件；准入名单让它们默认重投（代价只是多投一次）。
        s22 = fresh("c22", root)
        e22 = build_env(s22, {"STUB_CODE": "2", "STUB_STATE": "stubbed"})
        run(POLL, s22, e22, 1, sid="session-stub-0001")
        led22 = os.path.join(s22, "sched-event-delivered.jsonl")
        rows22 = [json.loads(x) for x in open(led22, encoding="utf-8") if x.strip()] \
            if os.path.exists(led22) else []
        run(POLL, s22, e22, 1, sid="session-stub-0001")
        n22 = len(calls_of(os.path.join(s22, "calls.log")))
        ok &= ck("㉒ state=stubbed（桩投递，不是真投达）⇒ 不记账、第二轮重投",
                 len(rows22) == 0 and n22 == 2, f"台账行={len(rows22)}（应 0）｜次轮投={n22}（应 2）")

        s23 = fresh("c23", root)
        e23 = build_env(s23, {"STUB_CODE": "2", "STUB_STATE": "queued_v9"})
        run(POLL, s23, e23, 1, sid="session-stub-0001")
        led23 = os.path.join(s23, "sched-event-delivered.jsonl")
        rows23 = [json.loads(x) for x in open(led23, encoding="utf-8") if x.strip()] \
            if os.path.exists(led23) else []
        run(POLL, s23, e23, 1, sid="session-stub-0001")
        n23 = len(calls_of(os.path.join(s23, "calls.log")))
        ok &= ck("㉓ ag-chat 将来新增**未知** state（queued_v9）⇒ 默认不记账、重投（准入名单的意义）",
                 len(rows23) == 0 and n23 == 2, f"台账行={len(rows23)}（应 0）｜次轮投={n23}（应 2）")

        # ── ㉔㉕ delivered 自报字段（陈方思 22:5x 建议 + CTO 210324 ③ 的口径冲突）──
        #   ㉔ 新状态但 ag-chat 自报 delivered=True ⇒ 自动跟上，算投达（她要的那条好处）
        s24 = fresh("c24", root)
        e24 = build_env(s24, {"STUB_CODE": "2", "STUB_STATE": "queued_v10", "STUB_DELIVERED": "true"})
        run(POLL, s24, e24, 1, sid="session-stub-0001")
        led24 = os.path.join(s24, "sched-event-delivered.jsonl")
        rows24 = [json.loads(x) for x in open(led24, encoding="utf-8") if x.strip()] \
            if os.path.exists(led24) else []
        run(POLL, s24, e24, 1, sid="session-stub-0001")
        n24 = len(calls_of(os.path.join(s24, "calls.log")))
        ok &= ck("㉔ 未知 state 但**自报 delivered=True** ⇒ 算投达、只投 1 次（未来新状态自动跟上）",
                 len(rows24) == 1 and n24 == 1, f"台账行={len(rows24)}（应 1）｜次轮投={n24}（应 1）")

        #   ㉕ deferred 自带 delivered=False（ag-chat.py:1270）⇒ **仍必须算投达**（CTO 210324 ③：
        #      "defer 投递只要拿到 chat_id 就记已投递"）。这一格是防止"改成 delivered 优先"把 8.33 倍那个洞还回去。
        s25 = fresh("c25", root)
        e25 = build_env(s25, {"STUB_CODE": "2", "STUB_STATE": "deferred", "STUB_DELIVERED": "false"})
        run(POLL, s25, e25, 1, sid="session-stub-0001")
        led25 = os.path.join(s25, "sched-event-delivered.jsonl")
        rows25 = [json.loads(x) for x in open(led25, encoding="utf-8") if x.strip()] \
            if os.path.exists(led25) else []
        run(POLL, s25, e25, 1, sid="session-stub-0001")
        n25 = len(calls_of(os.path.join(s25, "calls.log")))
        ok &= ck("㉕ defer + delivered=False ⇒ **仍算投达**（CTO 210324 ③；防止回退出 8.33 倍）",
                 len(rows25) == 1 and n25 == 1, f"台账行={len(rows25)}（应 1）｜次轮投={n25}（应 1）")

        #   ㉖ 已知坏状态 + 自报 delivered=True ⇒ **state 压过字段**（宁重投不丢；防止"不会说话的字段"覆盖明确状态）
        s26 = fresh("c26", root)
        e26 = build_env(s26, {"STUB_CODE": "2", "STUB_STATE": "stubbed", "STUB_DELIVERED": "true"})
        run(POLL, s26, e26, 1, sid="session-stub-0001")
        led26 = os.path.join(s26, "sched-event-delivered.jsonl")
        rows26 = [json.loads(x) for x in open(led26, encoding="utf-8") if x.strip()] \
            if os.path.exists(led26) else []
        run(POLL, s26, e26, 1, sid="session-stub-0001")
        n26 = len(calls_of(os.path.join(s26, "calls.log")))
        ok &= ck("㉖ stubbed 但自报 delivered=True ⇒ **state 压过字段**、不记账、重投（冲突时取保守侧）",
                 len(rows26) == 0 and n26 == 2, f"台账行={len(rows26)}（应 0）｜次轮投={n26}（应 2）")

        #   ㉗ 名单内自报 delivered=False（defer 常态）⇒ **记投达但必须留痕**（陈方思 233037 §三：
        #      "冲突不需要判红，但需要留痕——没有留痕的冲突才是错误"）
        s27 = fresh("c27", root)
        e27 = build_env(s27, {"STUB_CODE": "2", "STUB_STATE": "deferred", "STUB_DELIVERED": "false"})
        run(POLL, s27, e27, 1, sid="session-stub-0001")
        led27 = os.path.join(s27, "sched-event-delivered.jsonl")
        rows27 = [json.loads(x) for x in open(led27, encoding="utf-8") if x.strip()] \
            if os.path.exists(led27) else []
        dlog27 = os.path.join(s27, "sched-event-dedupe.log")   # 夹具里留痕文件叫这个名字（别自造）
        dtext27 = open(dlog27, encoding="utf-8").read() if os.path.exists(dlog27) else ""
        # ★ 2026-12-05 01:0x（陈方思 0030 §四）：㉗ 收紧为"**台账行自带标记**"，不再只看 stderr/dedupe 文本 ——
        #   否则 stderr 一关、dedupe 一删，㉗ 还是绿，但留痕已经没了。
        _note27 = (rows27[0].get("note") if rows27 else None)
        ok &= ck("㉗ defer 在名单内但自报 delivered=False ⇒ 记投达(1 行) **且该行带 note=in_allowlist_but_selfreport_false**",
                 len(rows27) == 1 and _note27 == "in_allowlist_but_selfreport_false",
                 f"台账行={len(rows27)}（应 1）｜note={_note27}｜dedupe留痕={'有' if '名单与自报不符' in dtext27 else '无'}")

        #   ㉙ 「坏状态压制」必须是**单向**的：名单内的正常态即使自报 delivered=False 也记投达。
        #      陈方思 000037 §二：`replied + delivered=false ⇒ 台账1` —— 否则"只要自报 False 就重投"，
        #      defer 那 800 行会重演。压制能且只能由 _BAD_STATES 发起。
        s29 = fresh("c29", root)
        e29 = build_env(s29, {"STUB_CODE": "0", "STUB_STATE": "replied", "STUB_DELIVERED": "false"})
        run(POLL, s29, e29, 1, sid="session-stub-0001")
        led29 = os.path.join(s29, "sched-event-delivered.jsonl")
        rows29 = [json.loads(x) for x in open(led29, encoding="utf-8") if x.strip()] \
            if os.path.exists(led29) else []
        run(POLL, s29, e29, 1, sid="session-stub-0001")
        n29 = len(calls_of(os.path.join(s29, "calls.log")))
        ok &= ck("㉙ replied + 自报 delivered=False ⇒ 仍记投达(1 行)、不重投（压制只能由坏状态发起，单向）",
                 len(rows29) == 1 and n29 == 1, f"台账行={len(rows29)}（应 1）｜次轮投={n29}（应 1）")

        #   ㉘ 尺子表头必须写清"影子/未投达/没跑"三种读法（否则看尺子的人分不清静与好）
        _r28 = subprocess.run([sys.executable, POLL, "--dup-ratio"],
                              capture_output=True, text=True,
                              env=dict(os.environ, SCHED_EVENT_DEDUPE_LOG=os.path.join(s27, "d28.log")))
        ok &= ck("㉘ 尺子表头印出三分法读法（影子/未投达/没跑）",
                 "读法" in _r28.stdout and "没跑" in _r28.stdout,
                 f"含读法={'读法' in _r28.stdout}｜含没跑={'没跑' in _r28.stdout}")

        # ── ㉚㉛ 一阶（变异体）带**前提断言**：变异体 rc 必须与现件一致 ─────────────
        #   ★ 2026-12-05 02:0x（陈方思 chat-20261205-013132 §二/§三）：她照挖时栽了两次 ——
        #     变异体因 ROOT 解析找不到兄弟件而 **rc=1、台账 0 行**，而这个 0 行与"机制无关"在数字上
        #     长得一模一样 ⇒ 差点把"崩了"读成"这一格不依赖该机制"。
        #     纪律：一阶格必须**先断言变异体跑起来了**（rc 与现件一致），再断言行数差异。
        _src = open(POLL, encoding="utf-8").read()
        _anchor_bad = "                  and _state not in _BAD_STATES\n"
        assert _anchor_bad in _src, "变异锚点丢失 ⇒ 这一格不可判，先修锚点"
        _mut30 = os.path.join(REPO, "tools", "_mut-badstates-%d.py" % os.getpid())
        _a30 = _src.index(_anchor_bad)
        open(_mut30, "w", encoding="utf-8").write(_src[:_a30] + _src[_a30 + len(_anchor_bad):])
        _ok30 = subprocess.run([sys.executable, "-m", "py_compile", _mut30],
                               capture_output=True).returncode == 0
        _det = []
        for _st in ("stubbed", "not_acked", "no_deliver", "cannot_start"):
            _sb = fresh("c30-" + _st, root)
            _ev = build_env(_sb, {"STUB_CODE": "2", "STUB_STATE": _st, "STUB_DELIVERED": "true"})
            _r_now = run(POLL, _sb, _ev, 1)
            _sb2 = fresh("c30m-" + _st, root)
            _ev2 = build_env(_sb2, {"STUB_CODE": "2", "STUB_STATE": _st, "STUB_DELIVERED": "true"})
            _r_mut = run(_mut30, _sb2, _ev2, 1)
            _l1 = os.path.join(_sb, "sched-event-delivered.jsonl")
            _l2 = os.path.join(_sb2, "sched-event-delivered.jsonl")
            _n_now = len([x for x in open(_l1, encoding="utf-8") if x.strip()]) if os.path.exists(_l1) else 0
            _n_mut = len([x for x in open(_l2, encoding="utf-8") if x.strip()]) if os.path.exists(_l2) else 0
            _rc_same = (_r_now.returncode == _r_mut.returncode)
            _det.append("%s: 现件 %d 行/rc=%d｜变异体 %d 行/rc=%d%s"
                        % (_st, _n_now, _r_now.returncode, _n_mut, _r_mut.returncode,
                           "" if _rc_same else " ← rc 不一致=变异体没跑起来"))
            _ok30 = _ok30 and _rc_same and _n_now == 0 and _n_mut == 1
        if os.path.exists(_mut30):
            os.unlink(_mut30)
        ok &= ck("㉚ 一阶：挖掉 bad-states 压制 ⇒ **四个坏态各自**变异体记 1 行（现件 0 行），且 rc 与现件一致",
                 _ok30, "｜".join(_det))

        #   ㉛ 一阶：挖掉 note= ⇒ note 必须变 None（且 rc 一致；否则是变异体崩了，不是机制无关）
        _anchor_note = 'note=("in_allowlist_but_selfreport_false" if _selfreport_conflict else None))'
        assert _anchor_note in _src, "note 锚点丢失 ⇒ 这一格不可判"
        _mut31 = os.path.join(REPO, "tools", "_mut-nonote-%d.py" % os.getpid())
        _a31 = _src.index(_anchor_note)
        open(_mut31, "w", encoding="utf-8").write(
            _src[:_a31] + ")" + _src[_a31 + len(_anchor_note):])
        _ok31 = subprocess.run([sys.executable, "-m", "py_compile", _mut31],
                               capture_output=True).returncode == 0
        _sb31 = fresh("c31", root)
        _ev31 = build_env(_sb31, {"STUB_CODE": "2", "STUB_STATE": "deferred", "STUB_DELIVERED": "false"})
        _r31 = run(_mut31, _sb31, _ev31, 1)
        _l31 = os.path.join(_sb31, "sched-event-delivered.jsonl")
        _rows31 = [json.loads(x) for x in open(_l31, encoding="utf-8") if x.strip()] \
            if os.path.exists(_l31) else []
        _note31 = _rows31[0].get("note") if _rows31 else "NO_ROW"
        if os.path.exists(_mut31):
            os.unlink(_mut31)
        ok &= ck("㉛ 一阶：挖掉 note= ⇒ 台账行 note 变 None（不是『没有行』），rc 与现件一致",
                 _ok31 and _r31.returncode == 0 and _note31 is None,
                 f"变异体 rc={_r31.returncode}（应 0）｜note={_note31}（应 None）｜行数={len(_rows31)}")

        #   ㉜ 三阶：**判据件自己崩了**，结论行仍必须打印，并明说"未评价 ≠ 通过"
        #      ★ 2026-12-05 03:0x（陈方思 chat-20261205-0300 §四②）：红=这一格不成立；崩=不知道哪几格成立。
        #        所以"崩"必须有自己的出口（rc=3）和结论行（已评价 K 格 / 其后未评价）。
        #      ★ 同族第二次实证：03:01 那 20 秒里，别的会话正在改 dispatch-poll（账投同源守卫），
        #        本件当场由 33 绿变 24 红 —— 若当时是裸 open 抛异常，整份自证会变成 0 格可读。
        _r32 = subprocess.run([sys.executable, os.path.abspath(__file__)],
                              capture_output=True, text=True,
                              env={**os.environ, "_SELFTEST_CRASH_AT": "3",
                                   "SCHED_EVENT_LEDGER": os.path.join(fresh("c32", root),
                                                                      "sched-event-delivered.jsonl")})
        _o32 = (_r32.stdout or "") + (_r32.stderr or "")
        ok &= ck("㉜ 三阶：判据件自身异常 ⇒ rc=3 且仍打印结论行（已评价 K 格；其后**未评价** ≠ 通过）",
                 _r32.returncode == 3 and "未评价" in _o32 and "自证" in _o32,
                 "rc=%d（应 3）｜含自证=%s｜含未评价=%s"
                 % (_r32.returncode, "自证" in _o32, "未评价" in _o32))

        # ── ㉝ 账投分裂守卫：**证它会拦**（不是只证它不误拦） ─────────────────────
        #   ★ 2026-12-05 04:0x（陈方思 chat-20261205-0400 §三①）：34 格只证明了"守卫不会误拦"，
        #     没有一格证明"它真会拦"；把 :1680 那行注释掉，之前照样全绿。
        #   ★ 抵达本格守卫的**三道前置闸**（少一条就到不了它，"0 投"会被误读成"它拦了"）：
        #     ①收件席位必须可解析（不存在的席位会让路由先失败 rc=2）②ALLOW_FIXTURE_DELIVER 必须关
        #     ③DISPATCH_QUEUE/REGISTRY 必须用生产路径（否则前一道夹具守卫接住）+ 幽灵单放行
        #   安全前提（为什么这一格不会真投）：把 AGCHAT 指向**符号链接**（realpath == 生产 ag-chat），
        #     于是守卫的 `_delivers_to_prod` 成立；收件席位故意写成**不存在**的名字，
        #     万一守卫失效，真 ag-chat 也只会 rc=4 cannot_start（解析不到会话）而投不出去 —— 失败模式是"没投"。
        #   ★ 2026-12-05 05:0x 更正（陈方思实测）：我原先写 rc=13 **错了**。13=E_AMBIGUOUS_SEAT（席位有多个
        #     分身，拒发让你选），"解析不到会话"是 **4=cannot_start**。结论（失败模式=没投）不变，
        #     但码号不许写进断言 —— 否则将来有人拿 13 去覆盖一个歧义席位场景，就会把两件事混成一件。
        s33 = fresh("c33", root)
        _link33 = os.path.join(s33, "ag-chat-prod-link.py")
        os.symlink(os.path.join(REPO, "tools/ag-chat.py"), _link33)
        e33 = build_env(s33, {"STUB_CODE": "2", "STUB_STATE": "deferred", "STUB_DELIVERED": "false"})
        e33["DISPATCH_AGCHAT"] = _link33                      # realpath == 生产 ag-chat ⇒ _delivers_to_prod
        # ★ 要**抵达**账投分裂守卫，必须让上两道守卫都不命中（实测第一版就到不了）：
        #   ① 夹具无投守卫（台账+队列都在夹具路径）⇒ 必须让队列/登记表用生产路径
        #   ② 幽灵单守卫 ⇒ 显式放行（本格不测它）
        for _k in ("DISPATCH_QUEUE", "DISPATCH_REGISTRY", "TASK_REGISTRY", "TASK_REGISTER_ROOT"):
            e33.pop(_k, None)
        e33["DISPATCH_SCHED_EVENT_ALLOW_PHANTOM"] = "1"
        e33.pop("DISPATCH_SCHED_EVENT_ALLOW_FIXTURE_DELIVER", None)
        r33 = run(POLL, s33, e33, 1, seat="无此席位-夹具", sid="session-stub-0001")
        led33 = os.path.join(s33, "sched-event-delivered.jsonl")
        n33 = len([x for x in open(led33, encoding="utf-8") if x.strip()]) if os.path.exists(led33) else 0
        o33 = (r33.stdout or "") + (r33.stderr or "")
        _d33 = os.path.join(s33, "sched-event-dedupe.log")
        _dt33 = open(_d33, encoding="utf-8").read() if os.path.exists(_d33) else ""
        # ★ 2026-12-05 05:0x（陈方思 §三"共线守卫"）：两道守卫在同一输入上都返回"不投" ⇒
        #   "后一道坏了"在**结果**上不可见（都是 0 投），只在**原因**上可见。所以断言必须是 reason 常量：
        #     state=fixture_no_deliver（前一道）  vs  state=ledger_split（后一道）
        #   任何一处改名，这里必须红。只断言"没投"会把两道守卫合并成一个不可解释的 0。
        s33b = fresh("c33b", root)
        e33b = build_env(s33b, {"STUB_CODE": "2", "STUB_STATE": "deferred", "STUB_DELIVERED": "false"})
        # build_env 默认开了 ALLOW_FIXTURE_DELIVER（放行夹具投递）⇒ 前一道守卫不会命中。
        # 要证它的"身份证"，必须把它也关掉（这正是 cell ⑤ 的同一开关）。
        e33b.pop("DISPATCH_SCHED_EVENT_ALLOW_FIXTURE_DELIVER", None)
        # 这一格要的是**前一道守卫**命中 ⇒ 用默认收件席位（席位存在才会走到 fixture-no-deliver；
        # 换成不存在的席位会先因路由解析失败退出，rc=2，就测不到这一格了 —— 实测踩到）
        r33b = run(POLL, s33b, e33b, 1, sid="session-stub-0001")
        _o33b = (r33b.stdout or "") + (r33b.stderr or "")
        ok &= ck("㉝-共线 前一道守卫的身份证 state=fixture_no_deliver（台账+队列都在夹具时）",
                 "fixture_no_deliver" in _o33b,
                 "含 fixture_no_deliver=%s｜含 ledger_split=%s（应 False）"
                 % ("fixture_no_deliver" in _o33b, "ledger_split" in _o33b))
        ok &= ck("㉝ 账投分裂守卫**真会拦**：夹具台账 + 生产 ag-chat ⇒ 不投、不记账、reason=ledger_split",
                 ("账投分裂" in _dt33 or "ledger_split" in o33) and "state=ledger_split" in o33 and n33 == 0
                 and len(calls_of(os.path.join(s33, "calls.log"))) == 0,
                 "rc=%s｜台账行=%d（应 0）｜桩调用=%d（应 0）｜含分裂提示=%s"
                 % (r33.returncode, n33,
                    len(calls_of(os.path.join(s33, "calls.log"))), "账投分裂" in _dt33))

        #   ㉝ 一阶：挖掉这道守卫 ⇒ 上面那一格必须转红（负控，证明这格能红）
        _anchor_g = "    if (_is_fixture_sched_ledger and _delivers_to_prod\n"
        _src2 = open(POLL, encoding="utf-8").read()
        if _anchor_g not in _src2:
            ok &= ck("㉝ 一阶：账投分裂守卫锚点仍在", False, "锚点丢失 ⇒ 该格不可判（守卫被改写/移走）")
        else:
            _mut33 = os.path.join(REPO, "tools", "_mut-splitguard-%d.py" % os.getpid())
            _g = _src2.index(_anchor_g)
            open(_mut33, "w", encoding="utf-8").write(
                _src2[:_g] + "    if False and (_is_fixture_sched_ledger and _delivers_to_prod\n"
                + _src2[_g + len(_anchor_g):])
            _sb33 = fresh("c33m", root)
            _l33 = os.path.join(_sb33, "ag-chat-prod-link.py")
            os.symlink(os.path.join(REPO, "tools/ag-chat.py"), _l33)
            _e33 = build_env(_sb33, {"STUB_CODE": "2", "STUB_STATE": "deferred", "STUB_DELIVERED": "false"})
            _e33["DISPATCH_AGCHAT"] = _l33
            for _k in ("DISPATCH_QUEUE", "DISPATCH_REGISTRY", "TASK_REGISTRY", "TASK_REGISTER_ROOT"):
                _e33.pop(_k, None)
            _e33["DISPATCH_SCHED_EVENT_ALLOW_PHANTOM"] = "1"
            _e33.pop("DISPATCH_SCHED_EVENT_ALLOW_FIXTURE_DELIVER", None)
            _r33m = run(_mut33, _sb33, _e33, 1, seat="无此席位-夹具", sid="session-stub-0001")
            _o33m = (_r33m.stdout or "") + (_r33m.stderr or "")
            _d33m = os.path.join(_sb33, "sched-event-dedupe.log")
            _dt33m = open(_d33m, encoding="utf-8").read() if os.path.exists(_d33m) else ""
            if os.path.exists(_mut33):
                os.unlink(_mut33)
            ok &= ck("㉝ 一阶：挖掉账投分裂守卫 ⇒ 上面那格转红（不再出现 split 提示 ⇒ 守卫确实在起作用）",
                     "账投分裂" not in _dt33m and "ledger_split" not in _o33m,
                     "变异体 rc=%s｜仍含分裂提示=%s（应 False）"
                     % (_r33m.returncode, "账投分裂" in _dt33m))

        # ── ㉞ 判据自身的写法禁令：幂等断言不许写"不超过 1 次" ────────────────
        #   ★ 一阶（本格"能红"的证法）必须满足两条，否则验证本身不可信：
        #     ① 变异体**自包含**：注入行不许引用只存在于别的格里的变量（她试过引用 ㉝ 的 n33 ⇒
        #        模块级 NameError ⇒ "㉞ 没打印"与"㉞ 通过"与"㉞ 没跑"三种情况长得一样）；
        #     ② 变异体 rc 必须与现件一致（否则崩了会被读成"这条禁令不依赖机制"）。
        #   ★ 陈方思 2026-12-05-0400 §三②："根本没投"时 `<= 1` 是假绿，而"根本没投"今晚已发生两次
        #     （影子行、账投分裂）。所以这条禁令本身也要有判据。
        _self37 = open(os.path.abspath(__file__), encoding="utf-8").read()
        _scan37 = _self37.split("㉞ 判据自身的写法禁令")[0]   # 只扫到本格标题之前，避免自指命中
        _bad_pat = [nm for nm, rx in (("le1", r"<=\s*1\b"), ("lt2", r"<\s*2\b"))
                    if re.search(rx, _scan37)]
        ok &= ck("㉞ 本件不许出现「不超过 N 次」式断言（le1 / lt2）——没投时那种写法是假绿",
                 not _bad_pat, "命中=%s（应空）" % (",".join(_bad_pat) or "无"))
        # NOPE38  ← 本格自指的截断哨兵：上面 split 用它把"检查用的样例串"排除在扫描范围外

        # ── ㊱ 自我寻址（state=self_addressed）：没投但不是错，必须有自己的格 ─────────
        #   ★ 2026-12-05 06:0x（陈方思 chat-20261205-0600 §二 覆盖率审计）：5 个 reason 常量里
        #     self_addressed **一格都没有**。而它正是"没投但不算错"这一类里最容易被写成
        #     `<= 1` 或"没投=异常"的那一格（今晚 le1 禁令的正面用例）。
        s36 = fresh("c36", root)
        e36 = build_env(s36, {"STUB_CODE": "0", "STUB_STATE": "replied"})
        e36["DSH_AG_ID"] = "chenxiaojiu"     # 与 route 的 ag 相同 ⇒ 自我寻址
        r36 = run(POLL, s36, e36, 1, sid="session-stub-0001")
        _o36 = (r36.stdout or "") + (r36.stderr or "")
        _led36 = os.path.join(s36, "sched-event-delivered.jsonl")
        _n36 = len([x for x in open(_led36, encoding="utf-8") if x.strip()]) if os.path.exists(_led36) else 0
        _c36 = len(calls_of(os.path.join(s36, "calls.log")))
        ok &= ck("㊱ 自我寻址 ⇒ state=self_addressed、rc=0、不投（桩 0 次）、不记账（0 行）",
                 "self_addressed" in _o36 and r36.returncode == 0 and _c36 == 0 and _n36 == 0,
                 "rc=%s（应 0）｜桩调用=%d（应 0）｜台账行=%d（应 0）｜含 self_addressed=%s"
                 % (r36.returncode, _c36, _n36, "self_addressed" in _o36))

        # ── ㉟ reason 常量覆盖率：每道守卫/分支都要"有格跟着长" ──────────────────
        #   ★ 陈方思 2026-12-05-0600 §二：把她 12 行正则审计做成本件的一格。
        #     挡的病：**新增一道守卫，判据不跟着长**（⑪ 幽灵单守卫那次就是，靠人肉发现）。
        #   实现：从两个被依赖工具的源码里抓 `state=<常量>`，逐个查本件（㉟ 之前的部分）有没有引用。
        _consts = set()
        for _rel in ("tools/dispatch-poll.py", "tools/scheduler-designate.py"):
            try:
                _t = open(os.path.join(REPO, _rel), encoding="utf-8").read()
            except OSError:
                continue
            _consts |= set(re.findall(r"state=([a-z][a-z0-9_]{2,})", _t))
        _mine = open(os.path.abspath(__file__), encoding="utf-8").read().split("㉟ reason 常量覆盖率")[0]
        _uncov = sorted(c for c in _consts if c not in _mine)
        ok &= ck("㉟ 每道守卫的 reason 常量都必须至少被一格断言（新增守卫不跟判据 ⇒ 这里红）",
                 not _uncov, "常量=%s｜未覆盖=%s" % (",".join(sorted(_consts)), ",".join(_uncov) or "无"))

        # ── ⑦⑧⑨ 投递倍数尺子（CTO chat-20261204-190649 口径：行数/唯一对象数 ==1） ──
        #    这把尺子量的是生产台账，所以三格都用**自己造的 chats.jsonl 夹具**跑真命令，
        #    并且必须证明：影子行（no_deliver）不算投递 —— 否则倍数会虚高。
        def chat_row(task, body_extra, nd):
            import json as _j
            text = ("【未声明来意】[调度事件] 任务=%s｜席位=陈正齐\n\n要调度：%s（触发源：dispatch-poll --enqueue）%s"
                    % (task, task, body_extra))
            return _j.dumps({"chat_id": "c-" + str(abs(hash((task, body_extra, nd))) % 10**8),
                             "from": "scheduler-designate", "type": "chat", "text": text,
                             "sent_at": "2026-12-04T18:4%s" % (0 if nd else 1),
                             "send_args": {"no_deliver": nd}}, ensure_ascii=False)

        def ratio(path):
            r = subprocess.run([sys.executable, POLL, "--dup-ratio", "--dup-file", path],
                               capture_output=True, text=True)
            return r.returncode, r.stdout + r.stderr

        f7 = os.path.join(root, "c7.jsonl")
        open(f7, "w", encoding="utf-8").write(
            chat_row("TSK-X-1", "", False) + "\n" + chat_row("TSK-X-1", "", False) + "\n")
        rc7, out7 = ratio(f7)
        ok &= ck("⑦ 尺子会红：同对象真投 2 次 ⇒ rc=1（2.00 倍）",
                 rc7 == 1 and "2.00" in out7, f"rc={rc7}")

        f8 = os.path.join(root, "c8.jsonl")
        open(f8, "w", encoding="utf-8").write(
            chat_row("TSK-X-1", "", False) + "\n" + chat_row("TSK-X-1", "", True) + "\n")
        rc8, out8 = ratio(f8)
        ok &= ck("⑧ 影子行不算投递：1 真投 + 1 影子 ⇒ rc=0（1.00 倍）",
                 rc8 == 0 and "1.00" in out8, f"rc={rc8}")

        f9 = os.path.join(root, "c9.jsonl")
        open(f9, "w", encoding="utf-8").write(chat_row("TSK-X-1", "", True) + "\n")
        rc9, out9 = ratio(f9)
        ok &= ck("⑨ 全是影子行 ⇒ 不可判 rc=2（空集不许绿）",
                 rc9 == 2, f"rc={rc9}")
        # ── ⑩ 周期腿：轮次号不进键/指纹（2026-12-04 自查，修前这一格必红） ────────
        #    `--once（周期触发 cycle-N）` 的 N 每轮都变；若它进了键或正文指纹，
        #    周期任务的幂等**永远不生效**。两个不同 cycle ⇒ 必须只投 1 次。
        sbp = fresh("c10", root)
        envp = build_env(sbp)
        runp1 = run(POLL, sbp, envp, 1, trigger="dispatch-poll --once（周期触发 cycle-111）")
        n1 = len(calls_of(os.path.join(sbp, "calls.log")))
        runp2 = run(POLL, sbp, envp, 1, trigger="dispatch-poll --once（周期触发 cycle-999）")
        n2 = len(calls_of(os.path.join(sbp, "calls.log")))
        ok &= ck("⑩ 周期腿：两个不同 cycle ⇒ 仍只投 1 次（轮次不进键）",
                 n1 == 1 and n2 == 1,
                 f"cycle-111 后={n1}｜cycle-999 后={n2}（应都 1）"
                 f"｜含跳过={'已投递' in (runp2.stdout + runp2.stderr)}")

        # ── ⑪ scheduler-designate 路径也必须是幂等的（CTO 191336：判据域漏了这个口） ──
        #    今天的复算证明生产重复的真凶就是它（from=scheduler-designate）。判据必须覆盖它，
        #    所以要：a) 连发两次只投 1 次；b) 挖掉它的去重块后必须变 2 次（一阶）。
        dsb = os.path.join(root, "designate")
        os.makedirs(dsb, exist_ok=True)
        fake = os.path.join(dsb, "fake-agchat.py")
        with open(fake, "w", encoding="utf-8") as f:
            f.write("import json,sys,os\n"
                    "p=os.environ['DSB_CALLS']\n"
                    "open(p,'a',encoding='utf-8').write(json.dumps(sys.argv[1:],ensure_ascii=False)+chr(10))\n"
                    "print(json.dumps({'code':0,'state':'deferred','chat_id':'chat-dsb-0001'}))\n")
        roster = os.path.join(dsb, "roster.json")
        clones = os.path.join(dsb, "clones.json")
        cfgf = os.path.join(dsb, "scheduler.json")
        with open(roster, "w", encoding="utf-8") as f:
            json.dump({"_comment": "fixture", "ags": [{"id": "chenxiaojiu", "name": "陈小九",
                       "seat": "vp", "status": "active", "session_id": "session-dp"}]}, f)
        with open(clones, "w", encoding="utf-8") as f:
            json.dump({"version": "test", "clones": [{"clone_id": "DP", "seat": "chenxiaojiu",
                       "instance_of": "chenxiaojiu", "dsh_title": "陈小九-CTO",
                       "sid_current": "session-dp"}]}, f)
        with open(cfgf, "w", encoding="utf-8") as f:
            json.dump({"event_channel": {"kind": "ag-chat", "delivery": "defer",
                                         "sender_by": "scheduler-designate"},
                       "candidates": [{"ag": "chenxiaojiu", "seat": "陈小九-CTO", "clone_id": "DP"}],
                       "active_scheduler": {"ag": "chenxiaojiu", "seat": "陈小九-CTO",
                                            "clone_id": "DP", "session_id": "session-dp",
                                            "since": "x", "by": "y", "reason": "fixture"}}, f)
        calls = os.path.join(dsb, "calls.jsonl")
        ledger = os.path.join(dsb, "ledger.jsonl")
        denv = dict(os.environ)
        denv.update({"SCHEDULER_CFG": cfgf, "SCHEDULER_ROSTER": roster, "SCHEDULER_CLONES": clones,
                     "SCHEDULER_CHANGES": os.path.join(dsb, "changes.jsonl"),
                     "SCHEDULER_SEAT_SEND": os.path.join(dsb, "no-such-seat-send.py"),
                     "SCHEDULER_AGCHAT": fake, "DSB_CALLS": calls,
                     "SCHED_EVENT_LEDGER": ledger, "SCHED_EVENT_FORCE": "",
                     # ★ 2026-12-05 02:3x：designate 补了幽灵单守卫（TSK-DSB-1 是夹具 id，
                     #   台账里没有）⇒ 夹具必须显式声明"我知道这是夹具单"，否则会被 E_TASK_PHANTOM 拒。
                     #   这不是给产品开口子：产线路径（不带该环境变量）照样拒幽灵单。
                     "SCHED_EVENT_ALLOW_PHANTOM": "1"})

        def ds_run(tool=None):
            return subprocess.run([sys.executable, tool or DESIGNATE, "--emit-event",
                                   "--task", "TSK-DSB-1"], capture_output=True, text=True, env=denv)

        r1 = ds_run()
        c1 = len(open(calls, encoding="utf-8").read().splitlines()) if os.path.exists(calls) else 0
        r2 = ds_run()
        c2 = len(open(calls, encoding="utf-8").read().splitlines()) if os.path.exists(calls) else 0
        ok &= ck("⑪ designate 路径：连发两次只投 1 次（打印『已投递，跳过』）",
                 c1 == 1 and c2 == 1 and "已投递" in (r2.stdout + r2.stderr),
                 f"首投={c1}｜再投={c2}（应仍 1）｜rc1={r1.returncode} rc2={r2.returncode}")

        # 一阶：挖掉 designate 的去重块 ⇒ ⑪ 必须转红
        mut2 = os.path.join(REPO, "tools", "_mut-scheduler-designate-%d.py" % os.getpid())
        dsrc = open(DESIGNATE, encoding="utf-8").read()
        try:
            i0 = dsrc.index('    _mod = _idem()')
            i1 = dsrc.index('    if not os.path.exists(argv[1]):')
            with open(mut2, "w", encoding="utf-8") as f:
                f.write(dsrc[:i0] + dsrc[i1:])
            if subprocess.run([sys.executable, "-m", "py_compile", mut2],
                              capture_output=True).returncode != 0:
                ok &= ck("一阶 designate 变异体语法检查", False, "变异体语法错 ⇒ 不可判")
            else:
                os.environ["SCHED_EVENT_LEDGER"] = os.path.join(dsb, "ledger-mut.jsonl")
                denv["SCHED_EVENT_LEDGER"] = os.path.join(dsb, "ledger-mut.jsonl")
                if os.path.exists(calls):
                    os.unlink(calls)
                ds_run(mut2)
                # ★ 守卫：调用记录不存在 ⇒ 记 0，并由下面的断言判红（不许裸 open 抛异常把整份自证打死）
                m1 = len(open(calls, encoding="utf-8").read().splitlines()) if os.path.exists(calls) else 0
                ds_run(mut2)
                m2 = len(open(calls, encoding="utf-8").read().splitlines()) if os.path.exists(calls) else 0
                os.environ.pop("SCHED_EVENT_LEDGER", None)
                ok &= ck("一阶 挖掉 designate 去重块 ⇒ ⑪ 转红（两次=2 次投递）",
                         m1 == 1 and m2 == 2, f"首投={m1}｜再投={m2}（期望 2）")
        finally:
            if os.path.exists(mut2):
                os.unlink(mut2)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    bad = [n for c, n in CELLS if not c]
    print()
    print("自证：%s（%d 格，红 %d）" % ("✅ 全绿" if not bad else "❌ 有红：" + "；".join(bad),
                                    len(CELLS), len(bad)))
    print("依赖指纹：%s   ← 红时先看这里：是我断言错了，还是被依赖的那行变了" % _dep_fp())
    return 0 if not bad else 1


def _conclusion(bad):
    """结论行：**无论正常结束还是崩了都要打**（陈方思 2026-12-05-0300 \u00a7\u56db）。"""
    print()
    print("\u81ea\u8bc1\uff1a%s\uff08%d \u683c\uff0c\u7ea2 %d\uff09" % ("\u2705 \u5168\u7eff" if not bad else "\u274c \u6709\u7ea2\uff1a" + "\uff1b".join(bad),
                                    len(CELLS), len(bad)))


if __name__ == "__main__":
    try:
        _rc = main()
    except Exception as _ex:
        # \u2605 \u5d29\u4e86\u4e5f\u8981\u8bf4\u6e05\uff1a\u8dd1\u5230\u7b2c\u51e0\u683c\u3001\u540e\u51e0\u683c\u672a\u8bc4\u4ef7\uff08\u4e0d\u662f\u901a\u8fc7\uff09\u3002
        print()
        print("\u81ea\u8bc1\uff1a\u274c \u5224\u636e\u4ef6\u81ea\u8eab\u5f02\u5e38\uff08\u5df2\u8bc4\u4ef7 %d \u683c\uff1b\u5176\u540e\u7684\u683c\u4e3a**\u672a\u8bc4\u4ef7** \u2260 \u901a\u8fc7\uff09\uff1a%r"
              % (len(CELLS), _ex))
        print("依赖指纹：%s" % _dep_fp())
        sys.exit(3)      # 3 = 判据件自身异常（与 1=有红 / 0=全绿 区分开）
    sys.exit(_rc)
