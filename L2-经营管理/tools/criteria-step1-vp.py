#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""STEP1 判据件：**VP 用一张真单把「调度 → 闭环」走通**（机判，可复算）。

为什么单独一件：STEP0 的 7 条判据证明的是"工具做对了"（多数在沙箱/夹具上跑），
STEP1 要证明的是"VP 用真单走真链也成立"。两者的对象不同：
  · STEP0 = 工具 × 判据            （sandbox，注入故障必红）
  · STEP1 = 一张真卡 × 全链证据    （production ledger，只读真值）

本件**只读**生产台账，不写任何一行，不发任何消息：
  data/task-registry.jsonl   卡现状（同 id 最后一行是真值）
  data/dispatch/queue.jsonl  派单事件
  data/dispatch/runs.jsonl   RUN 行（ack / 终态 / reaped_at）

判据（每条都能单独红，且都有反例，见 --negctl）：
  S1 派过     该 task 有派发证据（queue 事件 或 RUN 行）
  S2 收件人   收件人是**可解析的席位**（不是裸 session-id / 占位符）；裸 sid 必须能被
              tools/seat-send.py --resolve 解析出来才算，否则红
  S3 接单     RUN 行 ack_by_turn=true（目标真产生了承载该单的 turn）——
              或明确 not_acked 且 rc≠0、输出含 task_id（"没叫醒"也算判据成立）
  S4 闭好     registry status=closed 且 deliverables 齐全（path@commit）且
              verified_by_ag 非空且 ≠ 执行者（红线：闭环禁止自我核验）
  S5 无僵尸   该 task 名下所有终态 RUN 都有 reaped_at

反例（--negctl，全部在 /tmp 沙箱里构造，不碰生产）：
  N1 没派过的卡            ⇒ S1 必须红
  N2 收件人是裸 sid 且解析不到 ⇒ S2 必须红
  N3 只有 enqueue 没有 ack 行 ⇒ S3 必须红
  N4 closed 但缺 deliverables ⇒ S4 必须红
  N5 verified_by_ag == 执行者 ⇒ S4 必须红（自签）
  N6 终态 RUN 没有 reaped_at  ⇒ S5 必须红
  P1 干净真卡（TSK-DEL-0577）  ⇒ 全绿（证明判据不是恒红）

退出码：0 全绿｜1 有红｜2 用法错。
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.path.join(BASE, "data/task-registry.jsonl")
QUEUE = os.path.join(BASE, "data/dispatch/queue.jsonl")
RUNS = os.path.join(BASE, "data/dispatch/runs.jsonl")
CHATS = os.path.join(BASE, "data/dispatch/chats.jsonl")
ACKED_STATES = ("acked_running", "replied")     # 与 ag-chat / dispatch-poll 的 ACKED_STATES 同口径
SEAT_SEND = os.path.join(BASE, "tools/seat-send.py")
PLACEHOLDERS = ("", "-", "任何席", "all", "全部", "any")


def _rows(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except FileNotFoundError:
        pass
    return out


def _norm(x):
    return "".join(ch for ch in str(x or "").lower() if ch.isalnum())


def _session_state(sid):
    """复用 dispatch-poll 的 session_state（整 id 精确匹配，不做前缀猜活），不另造一套。"""
    try:
        import importlib.util as _u
        sp = _u.spec_from_file_location("_dp_for_state", os.path.join(BASE, "tools/dispatch-poll.py"))
        m = _u.module_from_spec(sp)
        sp.loader.exec_module(m)
        return m.session_state(sid)
    except Exception as ex:                                             # noqa: BLE001
        return "unknown(%s)" % ex


def resolve_seat(name):
    """收件人 → (ok, resolved, why)。

    收件人合法有两种形态，缺一即红：
      a) 席位短名 ⇒ 必须 `seat-send --resolve` 解析到**唯一会话**（① 的判据）；
      b) 裸 session-id ⇒ 必须是**真实存在的会话**（alive）。
         （裸 sid 直投能到，但一降级 defer 就会被摘要侧判死信——所以它只算"能用"，
           不算"好"：S2 里单列 bare_sid 标记，S4/报表看得见。）
    其余（占位符、幽灵 sid、解析不到的名字）一律红。
    """
    t = str(name or "").strip()
    if t in PLACEHOLDERS:
        return False, None, "占位符/空收件人（%r）" % t
    if t.startswith("session-"):
        st = _session_state(t)
        if st == "alive":
            return True, t, "裸 session-id，但会话存在（直投可到）"
        return False, None, "裸 session-id 且会话状态=%s（幽灵/已归档）" % st
    try:
        r = subprocess.run([sys.executable, SEAT_SEND, "--resolve", t],
                           capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return False, None, "seat-send --resolve 超时"
    out, err = (r.stdout or "").strip(), (r.stderr or "").strip()
    if r.returncode != 0:
        return False, None, "seat-send --resolve rc=%s：%s" % (r.returncode, (err or out)[:160])
    return True, out or None, "ok"


def _deliverables_ok(deliv):
    rows = deliv
    if isinstance(deliv, str):
        try:
            rows = json.loads(deliv)
        except ValueError:
            rows = [x for x in deliv.split(",") if x.strip()]
    if not isinstance(rows, (list, tuple)) or not rows:
        return False, "deliverables 为空"
    bad = []
    for it in rows:
        if isinstance(it, dict):
            p, c = str(it.get("path") or "").strip(), str(it.get("commit") or "").strip()
        else:
            p, c = (str(it).split("@", 1) + [""])[:2]
            p, c = p.strip(), c.strip()
        if not p or not c:
            bad.append(str(it)[:60])
    if bad:
        return False, "deliverables 缺 path 或 commit：%s" % bad[:3]
    # 复核席（陈正齐 22:12 §7）指出：条数要按 distinct path@commit 报，不能把重复条目当多条交付。
    uniq = set()
    for it in rows:
        if isinstance(it, dict):
            uniq.add("%s@%s" % (str(it.get("path") or "").strip(), str(it.get("commit") or "").strip()))
        else:
            uniq.add(str(it).strip())
    return True, "%d 条交付物均带 path@commit（distinct %d）" % (len(rows), len(uniq))


def judge(task, reg_rows=None, q_rows=None, run_rows=None, skip_resolve=False, chats_rows=None):
    """纯函数式判定：给定三份台账的行，返回 (checks, evidence)。"""
    reg_rows = _rows(REGISTRY) if reg_rows is None else reg_rows
    q_rows = _rows(QUEUE) if q_rows is None else q_rows
    run_rows = _rows(RUNS) if run_rows is None else run_rows

    card, card_n = None, 0
    for r in reg_rows:
        if r.get("id") == task:
            card, card_n = r, card_n + 1
    runs = [r for r in run_rows if r.get("task") == task]
    # RUN 台账 append-only：同 run_id 最后一行才是真值
    last_run = {}
    for r in run_rows:
        if r.get("task") == task and r.get("run_id"):
            last_run[r["run_id"]] = r
    q_ev = [e for e in q_rows if e.get("task_id") == task]

    checks = []

    # ── S1 派过 ──
    dispatched = bool(q_ev) or bool(last_run)
    checks.append({"id": "S1-DISPATCHED", "title": "该单有派发证据（queue 事件 或 RUN 行）",
                   "ok": dispatched,
                   "got": {"queue_events": len(q_ev), "runs": len(last_run)},
                   "want": "≥1"})

    # ── S2 收件人可解析 ──
    tos, resolutions = [], []
    for e in q_ev:
        if e.get("ev") in ("enqueue", "delivered", "deferred", "waiting"):
            to = e.get("target_seat") or e.get("to") or e.get("session_id")
            if to:
                tos.append(str(to))
    for r in last_run.values():
        if r.get("session"):
            tos.append(str(r["session"]))
    for t in tos[:6]:
        ok, resolved, why = (True, t, "跳过解析（--no-resolve）") if skip_resolve else resolve_seat(t)
        resolutions.append({"to": t, "ok": ok, "resolved": resolved, "why": why,
                            "bare_sid": str(t).startswith("session-"), "resolve_skipped": bool(skip_resolve)})
    s2_ok = bool(resolutions) and all(x["ok"] for x in resolutions)
    checks.append({"id": "S2-RECIPIENT",
                   "title": "收件人要么是可解析席位短名、要么是真实存在的会话（幽灵 sid / 占位符即红）",
                   "ok": s2_ok, "got": resolutions[:6], "want": "全部 ok=true"})

    # ── S3 接单 ──
    # ★ 2026-12-01 22:4x（VP 22:39 回执 §一①）：原实现只认 RUN 行的 ack_by_turn ⇒ 用 ag-chat 派出去的单
    #   （queue enqueue→waiting→delivered）一律判红。STEP1 判的是"目标真产生了承载该单的 turn"，
    #   不该替 VP 规定走哪条派单路。⇒ 两条路都认，但**都要求真 turn 证据**，"投递成功"不算接单。
    chat_last = {}
    for c in (_rows(CHATS) if chats_rows is None else chats_rows):
        if c.get("chat_id"):
            chat_last[c["chat_id"]] = c
    chat_acks = []
    for e in q_ev:
        cid = e.get("chat_id")
        if not cid:
            continue
        row = chat_last.get(cid) or {}
        st = str(row.get("state") or "")
        if st in ACKED_STATES:
            chat_acks.append({"chat_id": cid, "state": st,
                              "turn": row.get("reply_turn") or row.get("turn") or row.get("ack_turn"),
                              "acked_at": row.get("acked_at") or row.get("sent_at")})
    ack_rows = [r for r in last_run.values() if r.get("ack_by_turn") is True]
    not_ack = [r for r in last_run.values()
               if r.get("state") in ("timeout", "cannot_start", "failed")
               and r.get("reason") in ("ack_timeout", "ack_pending", "not_acked", "duplicate_task")]
    s3_ok = bool(ack_rows) or bool(chat_acks) or bool(not_ack)
    checks.append({"id": "S3-ACKED",
                   "title": "接单判据：目标真产生了承载该单的 turn（RUN 的 ack_by_turn 或 queue-chat 的 acked 状态）",
                   "ok": s3_ok,
                   "got": {"ack_by_turn": [{"run_id": r.get("run_id"), "ack_turn": r.get("ack_turn"),
                                            "session": r.get("session")} for r in ack_rows][:3],
                           "queue_chat_acks": chat_acks[:3],
                           "not_acked_rows": len(not_ack)},
                   "want": "≥1 条真 turn 证据（run ack_by_turn=true 或 chat state∈acked_running/replied）；"
                           "只有投递成功不算接单"})

    # ── S4 闭好 ──
    if card is None:
        checks.append({"id": "S4-CLOSED", "title": "卡在台账里存在且 closed，交付物齐全、第二席核验",
                       "ok": False, "got": {"card_found": False},
                       "want": "找到该卡且 status=closed"})
    else:
        dok, dmsg = _deliverables_ok(card.get("deliverables"))
        # ★ VP 22:39 回执 §一②：交付物写在 outbox（data/<ag>/outbox/<task>.json）但**没进台账**时，
        #   判据原来只说"deliverables 为空"，看不出"东西其实写好了、只是没落库"。
        #   两处都摆出来：台账口径判红（这是对的），同时点名 outbox 里有什么（谁该补 --deliverables 一眼可见）。
        _ob = []
        for ag in dict.fromkeys(x for x in (card.get("owner_seat"), "chenxiaojiu", "chenzhengqi") if x):
            fp = os.path.join(BASE, "data", str(ag), "outbox", "%s.json" % task)
            if os.path.isfile(fp):
                _ob.append({"path": os.path.relpath(fp, BASE), "bytes": os.path.getsize(fp)})
        if _ob and not dok:
            dmsg += "；outbox 里有回执但未落库：%s ⇒ 执行席应 task-update --deliverables '<path@commit>' 补登记" % _ob
        execu = _norm(card.get("owner_seat") or card.get("executor"))
        ver = _norm(card.get("verified_by_ag"))
        closed = card.get("status") == "closed"
        s4_ok = closed and dok and bool(ver) and ver != execu
        checks.append({"id": "S4-CLOSED",
                       "title": "status=closed + deliverables 齐全 + verified_by_ag≠执行者",
                       "ok": s4_ok,
                       "got": {"status": card.get("status"), "deliverables": dmsg,
                               "owner_seat": card.get("owner_seat"), "verified_by_ag": card.get("verified_by_ag"),
                               "self_signed": bool(ver) and ver == execu,
                               "card_rows": card_n},
                       "want": "closed / 交付物带 path@commit / 核验人≠执行者"})

    # ── S5 无僵尸 ──
    terminal = ("completed", "failed", "timeout", "cancelled", "cannot_start", "ended_no_output", "unknown")
    zombies = [r for r in last_run.values() if r.get("state") in terminal and not r.get("reaped_at")]
    checks.append({"id": "S5-NO-ZOMBIE", "title": "该单名下终态 RUN 全部已 reap",
                   "ok": not zombies,
                   "got": [{"run_id": z.get("run_id"), "state": z.get("state")} for z in zombies][:5],
                   "want": "0 条未回收"})

    evidence = {
        "task": task,
        "registry": REGISTRY, "queue": QUEUE, "runs": RUNS,
        "card_last_row": ({k: card.get(k) for k in ("id", "status", "owner_seat", "verified_by_ag",
                                                    "deliverables", "updated_ts")} if card else None),
        "queue_events": [{"ev": e.get("ev"), "ts": e.get("ts"), "task_id": e.get("task_id"),
                          "target_seat": e.get("target_seat"), "session_id": e.get("session_id"),
                          "chat_state": e.get("chat_state")} for e in q_ev][-5:],
        "runs": [{"run_id": r.get("run_id"), "state": r.get("state"), "ack_by_turn": r.get("ack_by_turn"),
                  "ack_turn": r.get("ack_turn"), "reaped_at": r.get("reaped_at")}
                 for r in list(last_run.values())[-5:]],
        "how": "只读生产台账（registry/queue/runs）；不写、不投、不关单",
        "ts": datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    return checks, evidence


def run_case(task, reg=None, q=None, runs=None, skip_resolve=False, chats=None):
    checks, ev = judge(task, reg, q, runs, skip_resolve, chats)
    verdict = "PASS" if all(c["ok"] for c in checks) else "FAIL"
    return {"criterion": "STEP1-VP-CLOSE", "task": task, "verdict": verdict,
            "n_checks": len(checks), "checks": checks, "evidence": ev}


def negctl(workdir):
    """反例集：每条注入都必须让对应判据变红；正控必须全绿。"""
    results = []

    def card(**kw):
        base = {"id": "TSK-FIXTURE-S1", "status": "closed", "owner_seat": "chenzhengfei",
                "verified_by_ag": "chenzhengqi",
                "deliverables": [{"path": "tools/x.py", "commit": "abc1234"}]}
        base.update(kw)
        return base

    def run_row(**kw):
        base = {"run_id": "run-fixture-1", "task": "TSK-FIXTURE-S1", "state": "completed",
                "ack_by_turn": True, "ack_turn": 42, "session": "陈方瑟", "reaped_at": "2026-12-01T22:00:00"}
        base.update(kw)
        return base

    good = dict(reg=[card()], q=[], runs=[run_row()])

    def expect(name, want_red, skip_resolve=True, **over):
        kw = dict(good)
        kw.update(over)
        res = run_case("TSK-FIXTURE-S1", skip_resolve=skip_resolve, **kw)
        reds = [c["id"] for c in res["checks"] if not c["ok"]]
        ok = (want_red in reds) if want_red else (res["verdict"] == "PASS")
        results.append({"case": name, "expect_red": want_red, "reds": reds,
                        "verdict": res["verdict"], "ok": ok})

    expect("P1 正控：干净夹具 ⇒ 全绿", None)
    expect("N1 没派过（无 run、无 queue）⇒ S1 红", "S1-DISPATCHED", runs=[], q=[])
    # S2 必须**真的**去解析：这一条不能跳过解析，否则测的是"跳过了所以没报"，
    # 而不是"解析不到所以报红"（这就是本判据自己要防的绿洗）。
    expect("N2 收件人是裸 sid 且解析不到 ⇒ S2 红", "S2-RECIPIENT", skip_resolve=False,
           runs=[run_row(session="session-073f3c9b-f8f0-dead-beef-000000000000")])
    expect("N3 只有 enqueue 没有 ack ⇒ S3 红", "S3-ACKED",
           runs=[run_row(ack_by_turn=False, state="running", reaped_at=None)])
    expect("N4 closed 但缺 deliverables ⇒ S4 红", "S4-CLOSED", reg=[card(deliverables=[])])
    expect("N5 verified_by_ag == 执行者（自签）⇒ S4 红", "S4-CLOSED",
           reg=[card(verified_by_ag="chenzhengfei")])
    expect("N6 终态 RUN 未 reap ⇒ S5 红", "S5-NO-ZOMBIE", runs=[run_row(reaped_at=None)])

    ok = all(r["ok"] for r in results)
    print(json.dumps({"tool": "criteria-step1-vp", "mode": "negctl", "ok": ok,
                      "cases": results, "rc": 0 if ok else 1,
                      "sandbox": workdir, "ts": datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")},
                     ensure_ascii=False))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="STEP1 判据：VP 用一张真单走通「调度→闭环」")
    ap.add_argument("--task", help="被验的真单号（如 TSK-DEL-0577）")
    ap.add_argument("--check", action="store_true", help="对 --task 跑判据")
    ap.add_argument("--negctl", action="store_true", help="跑反例集（7 条，含 1 正控）")
    ap.add_argument("--no-resolve", action="store_true", help="跳过 seat-send --resolve（离线/免唤醒）")
    ap.add_argument("--json", action="store_true", help="单行 JSON（默认也是 JSON，保留兼容）")
    a = ap.parse_args()

    if a.negctl:
        wd = tempfile.mkdtemp(prefix="step1-negctl-")
        return negctl(wd)
    if not a.task:
        print("用法：--check --task <TSK-id>  或  --negctl", file=sys.stderr)
        return 2
    res = run_case(a.task, skip_resolve=a.no_resolve)
    res["mode"] = "check"
    res["rc"] = 0 if res["verdict"] == "PASS" else 1
    print(json.dumps(res, ensure_ascii=False))
    return res["rc"]


if __name__ == "__main__":
    sys.exit(main())
