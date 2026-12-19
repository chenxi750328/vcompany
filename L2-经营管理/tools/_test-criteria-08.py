#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/_test-criteria-08.py — 判据⑧（调度事件路由）自证：15 条断言，全绿才 rc=0。

判据件是 `tools/criteria-08-scheduler-route.py`；本文件只做**反例优先**的断言：
  · 每条"绿"的断言都配一条"必须红"的注入（否则判据可能只是恒绿）；
  · 每条断言都核**退出码 + 点名的错误码**，不核"有没有打印过字"；
  · 全部跑在 mkdtemp 沙箱（/tmp），生产台账、生产 config、队列一律不写。

跑法：python3 tools/_test-criteria-08.py [-v]
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CRIT = os.path.join(BASE, "tools/criteria-08-scheduler-route.py")
POLL = os.path.join(BASE, "tools/dispatch-poll.py")
CFG = os.path.join(BASE, "config/dispatch/scheduler.json")
ROSTER = os.path.join(BASE, "config/dispatch/roster.json")
MARKER = "[调度事件]"
VERBOSE = "-v" in sys.argv

BOX = tempfile.mkdtemp(prefix="c08-test-")
PASS, FAIL = [], []


def run(cmd, env_extra=None, timeout=300):
    env = os.environ.copy()
    env.update(env_extra or {})
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  %s %s%s" % ("✅" if cond else "❌", name, "" if cond else "  ← " + str(detail)[:400]))
    return cond


def jload(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def jdump(p, obj):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def write_chats(path, to, task="TSK-T", marker=MARKER):
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps({"chat_id": "chat-%s" % task, "from": "dispatch-poll", "to": to,
                            "state": "deferred", "delivered_real": False,
                            "text": "%s 任务=%s" % (marker, task),
                            "sent_at": "2026-12-01T00:00:00"}, ensure_ascii=False) + "\n")
    return path


def cfg_variant(name, mutate):
    cfg = jload(CFG)
    mutate(cfg)
    p = os.path.join(BOX, name)
    jdump(p, cfg)
    return p


def main():
    good = jload(CFG)
    seat = (good.get("active_scheduler") or {}).get("seat") or ""
    print("[test] 判据⑧自证（沙箱 %s）｜登记表调度器=%s" % (BOX, seat))

    # ── A1 健康态：登记表 + 与之一致的台账 ⇒ rc=0 ──
    chats_ok = write_chats(os.path.join(BOX, "chats-ok.jsonl"), seat)
    rc, out = run([sys.executable, CRIT, "--check"], {"C08_CHATS": chats_ok})
    check("A1 健康态 rc=0（登记表==台账收件人）", rc == 0, out[-400:])

    # ── A2 硬编码注入（隔离到 C4）⇒ rc=1 且点名 token ──
    mut = os.path.join(BOX, "poll-hardcoded.py")
    src = open(POLL, encoding="utf-8").read()
    anchor = 'argv = [sys.executable, AGCHAT, "send", "--to", route["seat"],'
    if anchor in src:
        open(mut, "w", encoding="utf-8").write(
            src.replace(anchor, 'argv = [sys.executable, AGCHAT, "send", "--to", "%s",' % seat, 1))
        rc, out = run([sys.executable, CRIT, "--check", "--tool", mut], {"C08_CHATS": chats_ok})
        check("A2 硬编码收件人 ⇒ rc=1 + E_HARDCODED_SEAT（且 C2 仍绿=隔离）",
              rc == 1 and "E_HARDCODED_SEAT" in out and seat in out
              and "E_ROUTE_UNAVAILABLE" not in out, out[-500:])
    else:
        check("A2 硬编码收件人 ⇒ rc=1 + E_HARDCODED_SEAT", False, "注入锚点丢失，判据锚点漂移")

    # ── A3 只在注释/docstring 里出现席位名 ⇒ 不许红（防误伤历史案例说明） ──
    doc_only = os.path.join(BOX, "poll-doconly.py")
    patched = src.replace('"""tools/dispatch-poll.py',
                          '"""tools/dispatch-poll.py\n\n历史案例（仅说明，不是路由）：%s 曾因表无人读而收不到事件。\n' % seat, 1)
    patched = patched.replace("ROSTER = os.environ.get",
                              "# 案例：%s 的收件人从此处读，不写死\nROSTER = os.environ.get" % seat, 1)
    open(doc_only, "w", encoding="utf-8").write(patched)
    rc, out = run([sys.executable, CRIT, "--check", "--tool", doc_only], {"C08_CHATS": chats_ok})
    check("A3 仅注释/docstring 提到席位名 ⇒ rc=0（不误伤案例说明）", rc == 0, out[-400:])

    # ── A4 登记表缺失 ⇒ poll rc=71 + 判据 rc=1 点名 E_SCHEDULER_CFG_MISSING ──
    rc_p, out_p = run([sys.executable, POLL, "--sched-route"],
                      {"DISPATCH_SCHEDULER_CFG": os.path.join(BOX, "no-such.json")})
    rc, out = run([sys.executable, CRIT, "--check"],
                  {"C08_SCHEDULER_CFG": os.path.join(BOX, "no-such.json"), "C08_CHATS": chats_ok})
    check("A4 登记表缺失 ⇒ 派单 rc=71 + 判据 rc=1（E_SCHEDULER_CFG_MISSING）",
          rc_p == 71 and rc == 1 and "E_SCHEDULER_CFG_MISSING" in out_p and "E_SCHEDULER_CFG_MISSING" in out,
          "poll_rc=%s check_rc=%s" % (rc_p, rc))

    # ── A5 无 active_scheduler ⇒ rc=71 + E_SCHEDULER_NO_ACTIVE ──
    c_noactive = cfg_variant("cfg-noactive.json", lambda c: c.pop("active_scheduler", None))
    rc_p, out_p = run([sys.executable, POLL, "--sched-route"], {"DISPATCH_SCHEDULER_CFG": c_noactive})
    rc, out = run([sys.executable, CRIT, "--check"], {"C08_SCHEDULER_CFG": c_noactive, "C08_CHATS": chats_ok})
    check("A5 无 active_scheduler ⇒ rc=71 + 判据 rc=1（E_SCHEDULER_NO_ACTIVE）",
          rc_p == 71 and rc == 1 and "E_SCHEDULER_NO_ACTIVE" in out_p and "E_SCHEDULER_NO_ACTIVE" in out,
          "poll_rc=%s check_rc=%s" % (rc_p, rc))

    # ── A6 不在编制表 ⇒ rc=72 + E_SCHEDULER_NOT_IN_ROSTER ──
    c_notin = cfg_variant("cfg-notin.json", lambda c: c.__setitem__(
        "active_scheduler", {"ag": "nosuchag", "seat": "陈不存在-XYZ", "session_id": "session-0"}))
    rc_p, out_p = run([sys.executable, POLL, "--sched-route"], {"DISPATCH_SCHEDULER_CFG": c_notin})
    rc, out = run([sys.executable, CRIT, "--check"], {"C08_SCHEDULER_CFG": c_notin, "C08_CHATS": chats_ok})
    check("A6 不在编 ⇒ rc=72 + 判据 rc=1（E_SCHEDULER_NOT_IN_ROSTER）",
          rc_p == 72 and rc == 1 and "E_SCHEDULER_NOT_IN_ROSTER" in out_p
          and "E_SCHEDULER_NOT_IN_ROSTER" in out, "poll_rc=%s check_rc=%s" % (rc_p, rc))

    # ── A7 在编但会话解析不到 ⇒ rc=73 + E_SCHEDULER_SEAT_UNRESOLVED ──
    fake_roster = os.path.join(BOX, "roster-fake.json")
    rows = [dict(a) for a in jload(ROSTER).get("ags", [])]
    rows.append({"id": "chenfake", "name": "陈假席", "seat": "fake", "status": "active", "session_id": None})
    jdump(fake_roster, {"ags": rows})
    c_unres = cfg_variant("cfg-unres.json", lambda c: c.__setitem__(
        "active_scheduler", {"ag": "chenfake", "seat": "陈假席", "session_id": None}))
    rc_p, out_p = run([sys.executable, POLL, "--sched-route"],
                      {"DISPATCH_SCHEDULER_CFG": c_unres, "DISPATCH_ROSTER": fake_roster})
    rc, out = run([sys.executable, CRIT, "--check"],
                  {"C08_SCHEDULER_CFG": c_unres, "C08_ROSTER": fake_roster, "C08_CHATS": chats_ok})
    check("A7 在编但解析不到会话 ⇒ rc=73 + 判据 rc=1（E_SCHEDULER_SEAT_UNRESOLVED）",
          rc_p == 73 and rc == 1 and "E_SCHEDULER_SEAT_UNRESOLVED" in out_p
          and "E_SCHEDULER_SEAT_UNRESOLVED" in out, "poll_rc=%s check_rc=%s" % (rc_p, rc))

    # ── A8 事件信道 delivery 非法 ⇒ rc=74 + E_SCHEDULER_CHANNEL ──
    c_badchan = cfg_variant("cfg-badchan.json",
                            lambda c: c["event_channel"].__setitem__("delivery", "telepathy"))
    rc_p, out_p = run([sys.executable, POLL, "--sched-route"], {"DISPATCH_SCHEDULER_CFG": c_badchan})
    rc, out = run([sys.executable, CRIT, "--check"], {"C08_SCHEDULER_CFG": c_badchan, "C08_CHATS": chats_ok})
    check("A8 delivery 非法 ⇒ rc=74 + 判据 rc=1（E_SCHEDULER_CHANNEL）",
          rc_p == 74 and rc == 1 and "E_SCHEDULER_CHANNEL" in out_p and "E_SCHEDULER_CHANNEL" in out,
          "poll_rc=%s check_rc=%s" % (rc_p, rc))

    # ── A9 台账收件人 ≠ 登记表 ⇒ rc=1 + 两边都点名 ──
    chats_bad = write_chats(os.path.join(BOX, "chats-bad.jsonl"), "陈正齐", task="TSK-MISMATCH")
    rc, out = run([sys.executable, CRIT, "--check"], {"C08_CHATS": chats_bad})
    check("A9 台账收件人不一致 ⇒ rc=1 + E_LEDGER_RECIPIENT_MISMATCH（点名两边）",
          rc == 1 and "E_LEDGER_RECIPIENT_MISMATCH" in out and "陈正齐" in out and seat in out, out[-500:])

    # ── A10 无证据：默认 W（rc=0），--require-evidence ⇒ rc=1 ──
    empty = os.path.join(BOX, "chats-empty.jsonl")
    open(empty, "w").close()
    rc_soft, out_soft = run([sys.executable, CRIT, "--check"], {"C08_CHATS": empty})
    rc_hard, out_hard = run([sys.executable, CRIT, "--check", "--require-evidence"], {"C08_CHATS": empty})
    check("A10 无台账证据：默认 rc=0+W，--require-evidence ⇒ rc=1",
          rc_soft == 0 and "W_NO_EVENT_EVIDENCE" in out_soft and rc_hard == 1
          and "E_NO_EVENT_EVIDENCE" in out_hard, "soft=%s hard=%s" % (rc_soft, rc_hard))

    # ── A11 标记漂移 ⇒ E_MARKER_DRIFT（判据自己先红，免得看不见事件） ──
    drift = os.path.join(BOX, "poll-marker-drift.py")
    open(drift, "w", encoding="utf-8").write(
        src.replace('SCHED_EVENT_MARK = "%s"' % MARKER, 'SCHED_EVENT_MARK = "[sched-event]"', 1))
    rc, out = run([sys.executable, CRIT, "--check"], {"C08_DISPATCH_POLL": drift, "C08_CHATS": chats_ok})
    check("A11 事件标记漂移 ⇒ rc=1 + E_MARKER_DRIFT", rc == 1 and "E_MARKER_DRIFT" in out, out[-400:])

    # ── A12 负控：三态注入各必红 + 正控绿 ⇒ rc=0 ──
    rc, out = run([sys.executable, CRIT, "--negctl"])
    check("A12 --negctl rc=0（4 注入全红 + 正控绿）",
          rc == 0 and "全部按期望" in out and '"ok": true' in out, out[-600:])

    # ── A13 生产路径：--sched-route 的收件人 == 登记表（同一份真源） ──
    rc, out = run([sys.executable, POLL, "--sched-route"])
    payload = None
    for ln in reversed(out.strip().splitlines()):
        if ln.startswith("{"):
            payload = json.loads(ln)
            break
    check("A13 dispatch-poll --sched-route rc=0 且 to == 登记表 active_scheduler.seat",
          rc == 0 and payload and payload.get("seat") == seat
          and payload.get("source", "").startswith("scheduler.json"), "rc=%s payload=%s" % (rc, payload))

    # ── A14 派单 fail-closed：登记表缺失 ⇒ rc=71 且队列一行不增 ──
    q = os.path.join(BOX, "queue.jsonl")
    open(q, "w").close()
    env_q = {"DISPATCH_QUEUE": q, "DISPATCH_REGISTRY": os.path.join(BOX, "reg.jsonl"),
             "AG_CHAT_STORE": os.path.join(BOX, "chats-a14.jsonl"),
             "AG_CHAT_DIGEST": os.path.join(BOX, "digest-a14.jsonl"),
             "DISPATCH_SCHEDULER_CFG": os.path.join(BOX, "absent.json")}
    rc, out = run([sys.executable, POLL, "--enqueue", "--task", "TSK-A14", "--seat", "陈正齐",
                   "--note", "自证：登记表缺失时派单必须 fail-closed"], env_q)
    n = sum(1 for _ in open(q, encoding="utf-8"))
    check("A14 登记表缺失时 --enqueue ⇒ rc=71 且队列未变（0 行）",
          rc == 71 and n == 0 and "队列未变" in out, "rc=%s lines=%s" % (rc, n))

    # ── A15 正向派单：真投一条调度事件（--no-deliver）且 to == 登记表席位 ──
    env_ok = dict(env_q)
    env_ok.pop("DISPATCH_SCHEDULER_CFG", None)
    env_ok["DISPATCH_SCHED_EVENT_NO_DELIVER"] = "1"
    chats_a15 = os.path.join(BOX, "chats-a15.jsonl")
    env_ok["AG_CHAT_STORE"] = chats_a15
    env_ok["AG_CHAT_DIGEST"] = os.path.join(BOX, "digest-a15.jsonl")
    rc, out = run([sys.executable, POLL, "--enqueue", "--task", "TSK-A15", "--seat", "陈正齐",
                   "--note", "自证：派单同时把调度事件投给登记表席位"], env_ok)
    # 2026-12-01 21:55 修（原 A15 恒红）：`--no-deliver` 的语义就是**不落 chats 行**，
    # 却拿 chats 行当"投出去了"的证据 ⇒ 判据永远拿不到 tos=[]，与实现对错无关。
    # 改成核 dispatch-poll 自己打的那行收件人（真实解析结果），外加 chats 落盘只作旁证。
    tos = []
    if os.path.exists(chats_a15):
        for line in open(chats_a15, encoding="utf-8"):
            d = json.loads(line)
            if MARKER in ((d.get("text") or "") + (d.get("sent_head") or "")) and d.get("state"):
                tos.append(d.get("to"))
    m = re.search(r"\[sched-event\]\s+TSK-A15\s*→\s*(\S+?)（", out or "")
    printed = m.group(1) if m else None
    check("A15 正向派单：调度事件收件人 == 登记表席位（生产代码路径，--no-deliver 沙箱）",
          rc == 0 and (printed == seat or (tos and tos[-1] == seat)),
          "rc=%s printed_to=%s chats_to=%s" % (rc, printed, tos))

    # ── A16 自我寻址不是失败：调度器本人派单 ⇒ rc=0 + state=self_addressed（不是 rc=75）──
    env_self = dict(env_ok)
    env_self.pop("DISPATCH_SCHED_EVENT_NO_DELIVER", None)
    # ★ 2026-12-01 22:2x（陈正齐复核时 A16 抛 15/1 的根因）：原来把**调用方会话**的
    #   DSH_SESSION_ID 塞进被试进程。调用方不是调度器时（陈正齐的会话跑本脚本），
    #   self_addressed 分支根本触发不到 ⇒ A16 变成"看谁在跑"的环境依赖测试。
    #   判据件必须与调用方无关：这里直接取**登记表里调度器自己的** session/ag。
    _route_sid, _route_ag = "", ""
    try:
        _rc, _out = run([sys.executable, POLL, "--sched-route"], dict(env_ok))
        _i = (_out or "").find("{")
        if _i >= 0:
            _r = json.loads((_out or "")[_i:])
            _route_sid = str(_r.get("session_id") or "")
            _route_ag = str(_r.get("ag") or "")
    except Exception:                                                  # noqa: BLE001
        pass
    if not _route_sid:
        try:
            with open(os.path.join(ROOT, "config/dispatch/scheduler.json"), encoding="utf-8") as _f:
                _act = (json.load(_f) or {}).get("active_scheduler") or {}
            _route_sid = str(_act.get("session_id") or "")
            _route_ag = str(_act.get("ag") or "")
        except Exception:                                              # noqa: BLE001
            pass
    env_self["DSH_SESSION_ID"] = _route_sid
    env_self["DSH_AG_ID"] = _route_ag
    rc2, out2 = run([sys.executable, POLL, "--enqueue", "--task", "TSK-A16", "--seat", "陈正齐",
                     "--note", "自证：调度器本人派单，自我寻址不得判失败"], env_self)
    check("A16 调度器=发件人 ⇒ --enqueue rc=0 且 state=self_addressed（不判 rc=75 不完成）",
          bool(env_self["DSH_SESSION_ID"]) and rc2 == 0 and "self_addressed" in (out2 or ""),
          "rc=%s self_addressed=%s (无 DSH_SESSION_ID 则本条不适用)"
          % (rc2, "self_addressed" in (out2 or "")))

    print("\n[test] %d 通过 / %d 失败｜沙箱 %s" % (len(PASS), len(FAIL), BOX))
    if FAIL:
        print("[test] 失败项：" + "、".join(FAIL))
        return 1
    shutil.rmtree(BOX, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
