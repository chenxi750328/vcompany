#!/usr/bin/env python3
# ROLE: report/oneoff（无 rc 契约、非库）
# -*- coding: utf-8 -*-
"""dispatch-poll.py — 最简调度机制：轮询 + 幂等投递 + 失败必冒泡（TSK-DEC-0344 配套 / OR-INF-001 F-INF-06）

设计口径（总裁 2026-11-22 20:01：「设计一个最简单的调度机制，让 VP 一定能调度完」）：
  队列是磁盘真源（append-only），投递是幂等动作，**"没投成"必须自己冒出来**，
  而不是指望人记得跑 skill。

队列：data/dispatch/queue.jsonl（append-only，一行一条事件）
  入队：{"ev":"enqueue","task_id":..,"target_seat":..,"session_id":..,"spec_hash":..,"note":..,"ts":..}
  结果：{"ev":"delivered"|"failed"|"dead_target"|"waiting"|"abandoned","task_id":..,"attempts":..,"last_error":..,"ts":..}
  状态由事件折叠得到（最后一条结果事件为准），不原地改历史行。
  TSK-DEL-0570：waiting=目标会话睡着（ag-chat rc=3 not_acked），非终态、不计失败、不进告警、
  attempts 不增，下轮再叫；abandoned=重试上限到达 / --give-up 人工放弃，终态、出告警、历史保留。

用法：
  python3 tools/dispatch-poll.py --status            # 看积压（应投/已投/失败/滞留）
  python3 tools/dispatch-poll.py --once              # 跑一次轮询（幂等）
  python3 tools/dispatch-poll.py --once --dry-run    # 只看会投什么
  python3 tools/dispatch-poll.py --enqueue --task <id> --seat <seat> --session <sid> --note '...'
  环境：DISPATCH_QUEUE 可指定队列文件（沙箱测试用）；DISPATCH_STALE_MIN 滞留阈值（默认 120）
退出码：0 正常；1 本轮有失败或新增死目标（便于 timer 侧告警）

rc 表（已实现 · 机读比对：tools/_test-dispatch-rc-table.py 比对「本节集合」与「main() 实际 return 集合」）
  0   成功
  1   本轮有失败项（--once/--status 跑到失败且需要 timer 侧告警）
  2   参数/前置不满足（缺 --note、缺 --task 等）
  3   E_DUPLICATE_ENQUEUE —— 同 (task, session, spec_hash) 已有未终结入队；调用方按成功处理并回读
  10  E_TARGET_UNRESOLVED —— 席位/会话解析不出来，或目标会话不可投递（归档/不存在）
  11  E_DELIVER_FAILED —— 已入队但投递失败（可退避重试）
  12  E_SPEC_HASH_MISSING —— 工作路径未带 --spec-hash（fail-closed）
  13  E_STATUS_NOT_OPEN —— 台账该卡状态不是 open（含已终态），拒收不派
  64  用法错误（argparse / --sched-event 缺 --task）

rc 表（待实现 · 实现后必须移入上节，否则判据不会认）
  （无：1 已并入上表；10/11 已于 2026-12-06 按总裁裁定 TSK-DEC-0900=C 拆分落地；
  3 的语义只保留「重复入队 / 队列里没这个 task / 周期登记重复」三类）
"""
from __future__ import annotations
import hashlib, json, os, subprocess, sys, time, glob, re
from datetime import datetime, timedelta, timezone

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# ★ 2026-12-02 01:0x：队列原来**不跟夹具根走** —— 判据件把 TASK_REGISTRY 指到 /tmp 时，
#   入队仍写生产 data/dispatch/queue.jsonl，于是夹具 id（TSK-GRV-0001 / TSK-CRIT34-*）混进生产队列，
#   再由周期触发投给生产调度器。夹具必须整条链隔离：TASK_REGISTER_ROOT 有值就跟着走。
_root_env = os.environ.get("TASK_REGISTER_ROOT") or ""
_default_queue = (os.path.join(_root_env, "queue.jsonl") if _root_env
                  else os.path.join(BASE, "data/dispatch/queue.jsonl"))
QUEUE = os.environ.get("DISPATCH_QUEUE") or _default_queue
DSH_HOME = os.environ.get("DSH_HOME") or os.path.expanduser("~/.dsh-02")
MAIL_DIR = os.path.join(DSH_HOME, "storages/session-mail")
SESS_DIR = os.path.join(DSH_HOME, "sessions")
STALE_MIN = int(os.environ.get("DISPATCH_STALE_MIN", "120"))
# 预约租期（架构席条件②）：入队即"占住"这张卡 LEASE_SEC 秒；过期未投成 ⇒ 可被 --reap 回收。
LEASE_SEC = int(os.environ.get("DISPATCH_LEASE_SEC", "120"))
MAX_ATTEMPTS = 3
# TSK-DEL-0570 ②：--wait 原先硬编码 5 秒。对睡着的席，窗口短 ≠ 失败，rc=3 是「没叫醒」，
# 不是「叫不动」。窗口可配（默认 5，与旧行为兼容），别用调大 attempts 来假装修好。
ACK_WAIT = int(os.environ.get("DISPATCH_ACK_WAIT", "5"))
# 失败通知走 VP 通道，**不进总裁台**（总裁 2026-11-22 20:17：「进我工作台干啥」）
VP_SESSION = os.environ.get("DISPATCH_VP_SESSION") or "session-f610f467-db52-4cd2-9245-40fe8da26fa5"
NOTIFY_MIN = int(os.environ.get("DISPATCH_NOTIFY_MIN", "15"))
NOTIFY_STAMP = os.path.join(os.path.dirname(QUEUE), ".dispatch-notify-stamp")
TRIAGE = os.environ.get("DISPATCH_TRIAGE") or os.path.join(BASE, "data/dispatch/triage.jsonl")
# 周期调度登记表（TSK-DEL-0440 AC-1「定时触发 + 统一登记表」）：
# 真源在磁盘、append-only、换会话可重建；timer 停了必须能被 --open 判红。
SCHEDULE = os.environ.get("DISPATCH_SCHEDULE") or os.path.join(BASE, "data/dispatch/schedule.jsonl")
TIMER_UNIT = os.environ.get("DISPATCH_TIMER_UNIT", "dptest-dispatch-poll.timer")
# 台账真源（自动挑单用；沙箱测试用 DISPATCH_REGISTRY 覆盖）
REGISTRY = os.environ.get("DISPATCH_REGISTRY") or os.path.join(BASE, "data/task-registry.jsonl")
ESCALATE_ROUNDS = int(os.environ.get("DISPATCH_ESCALATE_ROUNDS", "3"))
TZ = timezone(timedelta(hours=8))
# ── D-1（TSK-GRV-0354）：「已投」必须有**真实投递证据**，不许拿"进了摘要队列"冒充 ─────────
# 真源是 data/dispatch/chats.jsonl 同一 chat_id 的最后一行（ag-chat 写的）：
#   delivered_real=true             ⇒ 真投（seat-send rc==0）
#   state ∈ ACKED_STATES            ⇒ 目标真的起过 turn / 回过话（acked 证据）
# 两条都没有（deferred / not_acked / 无记录）⇒ 这条投递**没叫醒目标**，不许写 ev=delivered。
CHATS = os.environ.get("AG_CHAT_STORE") or os.path.join(BASE, "data", "dispatch", "chats.jsonl")
ACKED_STATES = ("replied", "acked", "acked_running", "acked_no_reply", "acked_other")
# defer 进摘要队列后，同一指纹在该窗口内不重复投（否则每个 tick 往 30 分钟合并队列里灌一条重复）。
DEFER_HOLD_MIN = int(os.environ.get("DISPATCH_DEFER_HOLD_MIN", "30"))
# ── D-1 根因（TSK-GRV-0354）：收件人不许是**裸 session-id** ────────────────────
# 现场：deliver() 固定 `--to <裸 session-id>` ⇒ ag-chat 落摘要队列时 to 也是裸 sid ⇒
#   ag-chat-digest-flush 的 `_resolvable_to()` 一律拒收 `session-` 开头的收件人 ⇒
#   `skipped=unresolvable_to` 死信出队（台账实测 212 条 flush / 43 条死信 / 39 条 to 是裸 sid）。
# 修法：投之前先做 **sid → 可解析收件人名** 的反查，且**必须回路校验**（该名字要能解析回同一个 sid）。
# 不许"猜一个像名字的"：解析不回同一个会话就退回裸 sid，并在事件里写明 resolved=false。
DIGEST = os.environ.get("AG_CHAT_DIGEST") or os.path.join(BASE, "data", "dispatch", "ag-chat-digest.jsonl")
SEAT_SEND = os.environ.get("AG_CHAT_SEAT_SEND") or os.path.join(BASE, "tools", "seat-send.py")
# 死信历史基线：修复前（≤ 该时刻）的死信**只报不计红**（任务口径：历史 43 条不改，只报）。
# 取值依据（不是拍的）：台账里 43 条死信的最后一条 ts=2026-12-01T21:30:03+08:00（21:30 那班 cron flush），
# 本修复自 21:35 起生效 ⇒ 以 21:35 为界，之前的历史死信只报，之后的**新增死信一律判红**。
# D-1 根因修复落库时刻（commit 25d142fe 2026-12-01T21:45:38+08:00）。
# 判据说的是"**修复之后**还产生死信吗"，所以截止时刻必须是"修复真的落库"的时刻，
# 不是"我开始动手"的时刻——否则修复窗口内的存量会被算成新账（实测 2026-12-01 22:00:03
# 判出 1 条"新"死信，其 chat 建于 21:35:47，比修复落库早 10 分钟）。
DEADLETTER_CUTOFF = os.environ.get("DISPATCH_DEADLETTER_CUTOFF") or "2026-12-01T21:45:38+08:00"


def now():
    return datetime.now(TZ).isoformat(timespec="seconds")


def load_events(path=None):
    path = path or QUEUE
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        pass
    return out


def _dq():
    """载入唯一的队列折叠实现（2026-11-25 DP：两份实现必然漂移，收口到 lib）。"""
    import importlib.util as _iu
    import pathlib
    spec = _iu.spec_from_file_location("lib_dispatch_queue",
                                       str(pathlib.Path(__file__).parent / "lib-dispatch-queue.py"))
    m = _iu.module_from_spec(spec); spec.loader.exec_module(m)
    return m



# ── 预约/租约（架构席条件②）────────────────────────────────────────────────
def iso_in(seconds):
    return (datetime.now(TZ) + timedelta(seconds=seconds)).isoformat(timespec="seconds")


def next_attempt_epoch(events, task_id):
    """下一次尝试的 epoch：已有最大 epoch + 1；无 epoch 的历史行按 1 计。"""
    mx = 0
    for e in events:
        if e.get("task_id") != task_id:
            continue
        try:
            mx = max(mx, int(e.get("attempt_epoch") or 0))
        except (TypeError, ValueError):
            pass
    return mx + 1 if mx else 1


def reserve_expired(it):
    """预约是否已过期（没有 lease_until 的历史条目 = 过期，可被回收）。"""
    lu = _parse_ts(it.get("lease_until"))
    if lu is None:
        return True
    return lu <= _parse_ts(now())


def reap(events, dry_run=False):
    """回收过期预约：写 abandoned(attempt_epoch, next_attempt_epoch, reap_reason)。

    只处理"未终结且预约过期"的条目（queued/dispatched/waiting）；
    delivered/failed/dead_target/abandoned 等终态不碰 —— 它们不该被"回收"。
    """
    items = fold(events)
    done = []
    for tid, it in items.items():
        if it.get("status") not in ("queued", "dispatched", "waiting"):
            continue
        if not reserve_expired(it):
            continue
        cur = int(it.get("attempt_epoch") or 1)
        ev = {"ev": "abandoned", "task_id": tid, "target_seat": it.get("target_seat"),
              "session_id": it.get("session_id"), "spec_hash": it.get("spec_hash"),
              "attempt_epoch": cur, "next_attempt_epoch": cur + 1,
              "reap_reason": "lease_expired", "lease_until": it.get("lease_until"),
              "ts": now()}
        if not dry_run:
            append(ev)
        done.append(ev)
    return done


def fold(events):
    """事件折叠 → {task_id: item}。语义真源：tools/lib-dispatch-queue.py（本函数只是转发）。"""
    return _dq().fold(events)

def fingerprint(it):
    return f"{it.get('task_id')}|{it.get('session_id') or it.get('target_seat')}|{it.get('spec_hash') or '-'}"


def already_delivered(events, it):
    fp = fingerprint(it)
    for e in events:
        if e.get("ev") == "delivered" and e.get("task_id") == it["task_id"]:
            if f"{e.get('task_id')}|{e.get('session_id') or e.get('target_seat')}|{e.get('spec_hash') or '-'}" == fp:
                return True
    return False


# ── D-1：投递证据（真源 + 判据）─────────────────────────────────────────────

def chats_last():
    """{chat_id: 该 chat_id 的最后一行}。chats.jsonl 是 append-only，最后一行才是现状。"""
    out = {}
    try:
        with open(CHATS, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if d.get("chat_id"):
                    out[d["chat_id"]] = d
    except FileNotFoundError:
        return {}
    return out


def delivery_evidence(chat_row, delivery_mode, proto=None):
    """把"这次到底投没投成"读出来（不靠 --delivery 参数自证）。

    ★ 为什么不直接用 `--delivery direct` 就当已投：ag-chat 的**反复投递抑制**会把 direct 强行合并
      （repeat-suppress ⇒ 转摘要队列）。信不信参数都不对，只能读证据。
    证据两级（先台账、后协议回执），并写明来源 evidence_source：
      1) chats.jsonl 同一 chat_id 的最后一行（真源）：delivered_real=true，或 state ∈ ACKED_STATES；
      2) 台账里还没有这一行（老 stub / 台账不可读）⇒ 退回 ag-chat 的协议回执：
         code==0（replied，它真的等到了一轮）或 state ∈ ACKED_STATES。
         code==2 + state=deferred ⇒ **不是**投递（进摘要队列）；code==3/4 走失败分支，本函数不参与。
    """
    row = chat_row or {}
    proto = proto or {}
    if row:
        st = row.get("state")
        real = bool(row.get("delivered_real"))
        src = "chats"
    else:
        st = proto.get("state")
        real = (proto.get("code") == 0)
        src = "protocol"
    acked = st in ACKED_STATES
    return {"delivery": (row.get("send_args") or {}).get("delivery") or delivery_mode,
            "chat_state": st,
            # ★ TSK-GRV-0359（2026-12-01）：`delivered_real` 必须与 `real` 同口径。
            #   原实现只回 `row.get("delivered_real")`，而 ag-chat 在最后一行是 replied 时
            #   不带这个字段 ⇒ 事件行里写着 delivered_real=false/chat_state=replied，
            #   同一行自相矛盾（AC6 实测 21:41:19 那条）。真投=真叫醒=
            #   delivered_real=true **或** state∈ACKED_STATES，两者取或。
            "delivered_real": bool(real or acked),
            "acked": acked, "evidence_source": src,
            "real": bool(real or acked)}


def recipient_fields(info):
    """投递事件里的**收件人证据**（D-1 根因修复的判据载体）。

    为什么必须落盘：一件事只有落成字段才可事后复核。「这单投给的是席位名还是裸 sid」
    在 30 分钟后决定它会不会变死信 —— 而这个判断必须能在台账里查，不靠重跑。
    """
    r = (info or {}).get("recipient") or {}
    return {"to": (info or {}).get("to"),
            "recipient_verified": bool(r.get("verified")),
            "recipient_kind": r.get("kind"),
            "recipient_source": r.get("source") or None,
            "recipient_why": ((r.get("why") or "")[:300] or None)}


def recent_deferred(events, it):
    """同指纹最近已进摘要队列（DEFER_HOLD_MIN 内）⇒ 本 tick 不重复投。返回那条事件或 None。

    ★ 只认 `ev=deferred`（进摘要队列），**不拦 `ev=waiting`**（目标睡着）。
      因为 TSK-DEL-0570 的判据是"目标醒来 ⇒ 下一 tick 就投成"：waiting 必须每 tick 重试，
      中间插一个 30 分钟保持窗会把"醒来"推迟到窗口之后（实测 `_test-dispatch-0570.py` A7 变红）。
      "给睡着的目标重发"这件事由 ag-chat 自己的同文本去重（rc=20）+ 反复投递抑制兜，
      不在这里另造一套窗口。
    """
    fp = fingerprint(it)
    nowdt = datetime.now(TZ)
    for e in reversed(events):
        if e.get("ev") != "deferred":
            continue
        if f"{e.get('task_id')}|{e.get('session_id') or e.get('target_seat')}|{e.get('spec_hash') or '-'}" != fp:
            continue
        try:
            age = (nowdt - datetime.fromisoformat(e.get("ts"))).total_seconds() / 60
        except Exception:
            return e
        return e if age < DEFER_HOLD_MIN else None
    return None


def _parse_ts(v):
    """ISO 时间 → aware datetime；解析不了返回 None（**不许拿"解析失败"当"很久以前/很久以后"**）。"""
    try:
        d = datetime.fromisoformat(str(v).strip())
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=TZ)


def digest_dead_letters():
    """摘要台账里的死信（`skipped=unresolvable_to`）——**只读，不改一行历史**。

    D-1 ③（TSK-GRV-0354）：队列侧原来只能看见"我投了"，看不见"30 分钟后这封信被摘要侧
    判成死信、出队、永不投递"。这条通路必须能被同一个审计口报出来，否则"根因修没修好"
    只能靠人翻 digest 台账。

    口径：
      total       台账里全部死信行（历史 43 条也是事实，照报）
      new         > DEADLETTER_CUTOFF 的死信 ⇒ **判红**（修复后仍产生死信 = 根因没修好）
      historical  ≤ 截止时刻的死信 ⇒ **只报不计红**（任务口径：历史不改，只报）
    """
    rows, dead = [], []
    try:
        with open(DIGEST, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except (TypeError, ValueError):
                    continue
    except FileNotFoundError:
        return {"digest": DIGEST, "queue_rows": 0, "flushes": 0,
                "total": 0, "new": 0, "historical": 0, "cutoff": DEADLETTER_CUTOFF,
                "rows": [], "note": "摘要台账不存在（还没人用过 defer）"}
    cut = _parse_ts(DEADLETTER_CUTOFF)
    flushes = [r for r in rows if r.get("type") == "receipt_flush"]
    sent_ts = {}
    try:
        for _cid, _row in chats_last().items():
            sent_ts[_cid] = _row.get("ts") or _row.get("created_ts") or _row.get("sent_at")
    except Exception:                                                   # noqa: BLE001
        sent_ts = {}
    hist = new = 0
    for r in flushes:
        if r.get("skipped") != "unresolvable_to":
            continue
        ids = [str(x) for x in (r.get("chat_ids") or [])]
        t = _parse_ts(r.get("ts"))
        # ★ 2026-12-01：新旧必须按**信发出时刻**判，不能按摘要扫到它的时刻。
        #   实测：chat 建于 21:35:47，摘要 22:00:03 才扫到 ⇒ 旧口径把它记成"修复后新增死信"，
        #   而那条信比修复落库早 10 分钟。信的时间取 chats.jsonl 里该 chat_id 的 ts。
        t_sent = _parse_ts(sent_ts.get(ids[0])) if ids else None
        if t_sent and (not t or t_sent < t):
            t = t_sent
        is_new = bool(cut and t and t > cut)
        hist += 0 if is_new else 1
        new += 1 if is_new else 0
        dead.append({"historical": (not is_new), "ts": r.get("ts"),
                     "judged_ts": (t.isoformat() if t else None),
                     "chat_id": (ids[0] if ids else None), "chat_ids": ids, "n": len(ids),
                     "to": r.get("to"), "session": r.get("session"),
                     "why": r.get("why") or "unresolvable_to"})
    return {"digest": DIGEST, "queue_rows": len(rows), "flushes": len(flushes),
            "total": len(dead), "new": new, "historical": hist,
            "cutoff": DEADLETTER_CUTOFF, "rows": dead[:60],
            "note": "死信=摘要侧收件人不可解析（占位符/裸 session-id）⇒ 记账后出队，永不投递"}


def delivery_audit(limit=0, since=None, tail=0, all_rows=False):
    """判据（D-1）：**每条 ev=delivered 都必须有真实投递证据**，否则红。

    判绿条件（二者其一，都取自 chats.jsonl 同一 chat_id 的最后一行）：
      · delivered_real == true
      · state ∈ ACKED_STATES（目标真起过 turn / 回过话）
    判红：deferred / not_acked / 台账里查不到这一条 / 没有 chat_id。
    这不是"新增口径"，只是把本来写在台账里的证据摆到判据上。

    ★ D-1 ③（TSK-GRV-0354）追加：**死信必须可见**。
      同一审计口现在同时报摘要台账里的 `skipped=unresolvable_to` 死信，
      逐条点名 `chat_id` / `to` / `why`；`new`（截止时刻之后新增）> 0 ⇒ rc=1。
      历史死信只报不计红（台账 append-only，不改历史行）。

    ★ TSK-GRV-0359（2026-12-01 22:0x）：**作用域**。此前这个判据扫全量台账，
      于是 226 条修前历史（ev=delivered 但没有 chat_id）让它永久 rc=1 ⇒ 门禁退化成背景噪音，
      谁都学会无视它。口径改为：**只对作用域内的行判红**，作用域外的行仍逐条列出并计入
      `legacy`，**绝不隐藏**。
        · 默认作用域 = `--audit-since`（缺省取 DEADLETTER_CUTOFF，即 D-1 修复时刻）
        · `--audit-tail N` 只看最后 N 条 delivered
        · `--audit-all` 回到全量（红即红，历史也算数）
      判据本质没变：新增的 delivered 必须带证据；变的是"历史欠账不能把新账的门禁焊死"。
    """
    evs = load_events()
    rows = chats_last()
    green, red = [], []
    legacy = []
    seen = set()
    delivered = [e for e in evs if e.get("ev") == "delivered"]
    if tail and tail > 0:
        delivered = delivered[-int(tail):]
    scope_since = None if all_rows else (since or DEADLETTER_CUTOFF)
    for e in delivered:
        in_scope = True
        if scope_since:
            in_scope = str(e.get("ts") or "") >= str(scope_since)
        key = (e.get("task_id"), e.get("ts"))
        if key in seen:
            continue
        seen.add(key)
        cid = e.get("chat_id")
        row = rows.get(cid) if cid else None
        ev = delivery_evidence(row, e.get("delivery") or "?")
        rec = {"task_id": e.get("task_id"), "ts": e.get("ts"), "chat_id": cid,
               "session_id": e.get("session_id"), "chat_state": ev["chat_state"],
               "delivered_real": ev["delivered_real"]}
        if ev["real"]:
            green.append(rec)
        elif not in_scope:
            rec["why"] = ("作用域外历史行（ts < %s）：append-only 不许改写，只报不计红"
                          % scope_since)
            legacy.append(rec)
        else:
            rec["why"] = ("无 chat_id（事件没带凭据）" if not cid
                          else ("chats.jsonl 里查不到该 chat_id" if row is None
                                else "chat 台账说 state=%s / delivered_real=false ⇒ 没叫醒目标"
                                     % (ev["chat_state"] or "?")))
            red.append(rec)
    # ★ D-1 ③：收件人证据的分布 —— 有多少条派单的 `--to` 还是裸 sid（直投能到，但一降级就死信）
    bare = [{"task_id": e.get("task_id"), "ts": e.get("ts"), "to": e.get("to"),
             "recipient_why": e.get("recipient_why") or e.get("recipient_kind")}
            for e in evs
            if e.get("ev") in ("delivered", "deferred", "waiting")
            and e.get("recipient_verified") is False]
    dead = digest_dead_letters()
    if limit:
        red = red[:limit]; green = green[:limit]
    if scope_since:
        dead = dict(dead)
        dead["note"] = (dead.get("note") or "") + "｜delivered 判据作用域 since=%s（--audit-all 关掉）" % scope_since
    rc = 0 if (not red and dead["new"] == 0) else 1
    print(json.dumps({"ok": rc == 0, "check": "delivered_needs_real_evidence+no_new_dead_letters",
                      "queue": QUEUE, "chats": CHATS,
                      "delivered_rows": len(green) + len(red) + len(legacy),
                      "scope": {"since": scope_since, "tail": tail or None, "all": bool(all_rows),
                                "note": "只对作用域内的行判红；作用域外历史行进 legacy，不隐藏"},
                      "green": len(green), "red": len(red),
                      "legacy": {"rows": len(legacy), "red_rows": legacy[:10],
                                 "note": "修前历史欠账（无 chat_id / 无证据）：append-only 不许改写，只报不计红"},
                      "red_rows": red[:50],
                      # 死信（D-1 根因的判据）：total 是台账事实，new 才是"修没修好"的判据
                      "dead_letters": {k: dead[k] for k in
                                       ("digest", "total", "new", "historical", "cutoff", "note")},
                      # 红行点名：新死信在前（historical=false），历史死信在后（historical=true，只报）
                      "dead_letter_rows": (sorted(dead["rows"], key=lambda r: bool(r["historical"]))[:50]),
                      "bare_sid_recipients": {"count": len(bare), "rows": bare[:20],
                                              "note": ("recipient_verified=false = 该单 `--to` 用的是裸 session-id"
                                                       "（直投可送达；一旦 defer 降级就会被摘要侧判死信）")},
                      "red_because": {"delivered_without_evidence": len(red),
                                      "new_dead_letters": dead["new"]}},
                     ensure_ascii=False))
    return rc


def archived_ids():
    """workspace.json global.archivedSessionIds 里的 8 位前缀。"""
    out = set()
    for p in glob.glob(os.path.join(DSH_HOME, "workspace.json")) + glob.glob(os.path.join(DSH_HOME, "storages/workspace.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        for sid in ((d.get("global") or {}).get("archivedSessionIds") or []):
            out.add(str(sid)[:8])
    return out


def session_state(sid):
    """alive / archived / missing —— TSK-DEL-0457：必须**整 id 精确匹配**。

    旧实现只取 uuid 前 8 位做 glob（`*{short}*`），于是「前缀真、后缀错」的坏 sid
    会被判 alive：实测 session-073f3c9b-f8f0-dead-beef-… 与真实会话
    session-073f3c9b-3d6c-47e9-… 共享前缀 073f3c9b ⇒ 幽灵判活、入队照样成功。
    这类坏 sid 正是 2026-11-24 假已投递的存量来源（DP 实测 24 个死信 sid
    全部「前缀真、后缀错」）。
    """
    if not sid:
        return "missing"
    sid = str(sid).strip()
    if not sid.startswith("session-"):
        # 裸 uuid 归一（与 session_send 的 canonicalSid 同口径）
        if re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", sid, re.I):
            sid = "session-" + sid
        else:
            return "missing"
    short = sid.replace("session-", "")[:8]
    if short in archived_ids():
        return "archived"
    # 精确匹配会话目录名（DSH 的目录名就是整个 session-<uuid>）
    if glob.glob(os.path.join(SESS_DIR, "*", sid)):
        return "alive"
    # 兜底：旧布局（session.v4.jsonl.zstd 直接落在项目目录下），仍要求整个 id 出现在路径里
    for p in glob.glob(os.path.join(SESS_DIR, "*", "session.v4.jsonl.zstd")):
        if sid in p:
            return "alive"
    return "missing"


def resolve_session(session=None, seat=None):
    """把 --seat（席位名 / ag_id / 短 sid）解析成**完整** session_id。

    真源 reports/smartag-roster.json 的 ags[].session_id（唯一登记处）。
    返回 (sid, err)；err 非空 = 判红，调用方必须 rc≠0 且**不落队列**。
    为什么必须有这一层：--enqueue 原来只认 --session，而人手抄的 8 位短 id 发出去进死信箱
    （2026-11-24 VP 实证台账 12 行写短 id）⇒「按席位派单」这件事以前根本做不到。
    """
    if session:
        return str(session).strip(), None
    if not seat:
        return None, "E_TARGET_UNRESOLVED: 未给 --session 也未给 --seat（无法确定投给谁）"
    key = str(seat).strip()
    low = key.lower()
    idx = seat_index()
    cands = set()
    if key in idx:
        cands.add(idx[key])
    for k, v in idx.items():
        kl = str(k).lower()
        if kl == low:
            cands.add(v)
        elif str(v).lower() == low or str(v).lower().replace("session-", "") == low:
            cands.add(v)          # 允许直接给完整/短 sid
    cands.discard(None)
    cands.discard("")
    if not cands:
        return None, ("E_SEAT_UNRESOLVED: 席位 %r 在 %s 里找不到可投会话（未登记/无 session_id）"
                      % (seat, os.path.basename(ROSTER)))
    if len(cands) > 1:
        return None, ("E_SEAT_AMBIGUOUS: 席位 %r 对应多个会话 %s ⇒ 请用 --session 指定"
                      % (seat, sorted(cands)))
    return cands.pop(), None



# 卡终态（只读，用于 rc=13 拒收）。终态集合的唯一实现将收口到 tools/wf-semantics.py；
# 此处保留薄转发，避免本文件与 wf-dispatch 各写一份常量（R2 阻断项 B2/D2）。
_TERMINAL_CACHE = {}


def _ledger_terminal(task_id):
    """返回该任务在台账里的终态名；非终态/查不到 ⇒ None。"""
    if task_id in _TERMINAL_CACHE:
        return _TERMINAL_CACHE[task_id]
    terminal = {"closed", "done", "verified", "accepted"}
    st = None
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if r.get("id") == task_id:
                    st = r.get("status")
    except FileNotFoundError:
        st = None
    res = st if st in terminal else None
    _TERMINAL_CACHE[task_id] = res
    return res


def queued_duplicate(events, task_id, sid, spec_hash=None):
    """同指纹仍未终结（queued/delivered）⇒ 拒绝重复入队。

    判据（TSK-DEL-0440 用例 3）：同 TASK 同席位连发两次 --enqueue，第二次必须 rc≠0。
    """
    fp = "%s|%s|%s" % (task_id, sid, spec_hash or "-")
    for it in fold(events).values():
        if it.get("status") not in ("queued", "delivered"):
            continue
        if fingerprint(it) == fp:
            return it
    return None


def target_unresolved(sid):
    """TSK-DEL-0457 AC1~AC4：目标会话校验。返回 None=可投；否则返回错误串。

    口径（不是"能不能连上"，而是"这个会话在不在"）：
      alive    ⇒ 可投
      archived ⇒ 拒绝（归档会话投进去等于投进虚空，与 2026-11-24 幽灵 sid 事故同类）
      missing  ⇒ 拒绝
    只为「拒收不存在目标」，不改变真实会话的投递路径。
    """
    st = session_state(sid)
    if st == "alive":
        return None
    if not sid:
        return "E_TARGET_UNRESOLVED: 未给 session_id（--session 必填；只有 target_seat 无法解析到会话）"
    if st == "archived":
        return f"E_TARGET_UNRESOLVED: 目标会话 {sid} 已归档（不可投递）"
    return f"E_TARGET_UNRESOLVED: 目标会话 {sid} 不存在（本机 sessions 目录无此会话）"


# ── D-1 根因修复：sid → 可解析收件人名（回路校验）─────────────────────────────

_LABEL_PLACEHOLDERS = ("任何席", "all", "全部", "any")


def _label_shape_ok(label):
    """收件人名的**形态**判据 —— 与摘要侧 `_resolvable_to()` 同口径（不另造一套）。

    摘要侧只做形态判断（不看 roster）：`session-` 开头、占位符、含空格、超 32 字 ⇒ 一律判死信。
    这里必须提前按同一口径筛，否则我"解析成功"的名字到了 30 分钟后照样被打成死信。
    """
    t = str(label or "").strip()
    if not t or t.startswith("session-") or t in _LABEL_PLACEHOLDERS:
        return False
    return len(t) <= 32 and " " not in t


def _seat_send_resolve(name):
    """问 seat-send：这个名字解析到哪个会话（与 ag-chat/摘要侧同一真源，不另造解析）。"""
    try:
        p = subprocess.run([sys.executable, SEAT_SEND, "--resolve", str(name)],
                           capture_output=True, text=True, timeout=60)
    except Exception:                                                   # noqa: BLE001
        return None
    for line in reversed((p.stdout or "").strip().splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except (TypeError, ValueError):
            continue
        return d if d.get("ok") else None
    return None


def _recipient_candidates(sid, it=None):
    """sid → [(候选名, 来源)]，按可信度排序。**只产候选，不做判定**（判定在 resolve_recipient）。

    来源（都是已有登记，不新造表）：
      ① 队列事件里显式登记的 target_seat（人本来就说要投给谁）
      ② config/agnet/clones.json 的 sid_current → clone_id / dsh_title / seat
      ③ reports/smartag-roster.json 的 session → display / ag
      ④ config/dispatch/roster.json 的 session_id → name / id
      ⑤ RUN 台账（RUN_LAYER_RUNS）里该 session 的 seat / ag（任务书点名要用 run 行的 seat 字段）
    """
    out = []

    def _add(name, src):
        n = str(name or "").strip()
        if n:
            out.append((n, src))

    ts = str((it or {}).get("target_seat") or "").strip()
    if ts:
        _add(ts, "queue.target_seat")
    try:
        cl = json.load(open(os.path.join(BASE, "config/agnet/clones.json"), encoding="utf-8"))
        for c in (cl.get("clones") or []):
            if sid in (c.get("sid_current"), c.get("session_id"), c.get("sid")):
                _add(c.get("clone_id"), "clones.clone_id")
                _add(c.get("dsh_title"), "clones.dsh_title")
                _add(c.get("seat"), "clones.seat")
    except Exception:                                                   # noqa: BLE001
        pass
    for path, keys in ((os.path.join(BASE, "reports/smartag-roster.json"), ("display", "ag", "name")),
                       (os.path.join(BASE, "config/dispatch/roster.json"), ("name", "id"))):
        try:
            d = json.load(open(path, encoding="utf-8"))
        except Exception:                                               # noqa: BLE001
            continue
        items = d.get("agents") or d.get("ags") or []
        if isinstance(items, dict):
            items = [dict(v, **({"id": k} if "id" not in v else {})) for k, v in items.items()]
        for a in items:
            if not isinstance(a, dict):
                continue
            if sid in (a.get("session"), a.get("session_id")):
                for k in keys:
                    _add(a.get(k), "%s.%s" % (os.path.basename(path), k))
    try:
        runs = os.environ.get("RUN_LAYER_RUNS") or os.path.join(BASE, "data", "dispatch", "runs.jsonl")
        for line in open(runs, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except (TypeError, ValueError):
                continue
            if r.get("session") == sid:
                _add(r.get("seat"), "runs.seat")
                _add(r.get("ag"), "runs.ag")
    except Exception:                                                   # noqa: BLE001
        pass
    # 去重保序
    seen, uniq = set(), []
    for n, s in out:
        if (n, s) in seen:
            continue
        seen.add((n, s))
        uniq.append((n, s))
    return uniq


def resolve_recipient(sid, it=None):
    """裸 session-id → **可解析收件人名**。判据是**回路校验**：候选名必须解析回同一个 sid。

    返回值（投递事件里原样落盘，事后可复核）：
      {
        "to": <要传给 --to 的名字；解析不出就是原 sid>,
        "verified": bool,            # true = 该名字经 seat-send 解析回来就是本会话
        "kind": "seat_label"|"session_id",
        "source": "clones.clone_id"…, # 名字出自哪张登记表
        "why": "…",                   # verified=false 时必写原因（不许静默）
        "tried": [[候选, 来源, 为什么不算], …]
      }

    ★ 为什么不直接"把 sid 换成席位名就算完"：裸席位名在 clones.json 下可能对应 ≥2 个分身
      （chenxiaojiu → main/QWFN/DP/QWFN2），摘要侧也会把歧义名判死信。回路校验同时
      排掉"歧义"和"过期登记"这两类：解析回来的 sid 不相等 ⇒ 不用这个名字。
    """
    tried = []
    for name, src in _recipient_candidates(sid, it):
        if not _label_shape_ok(name):
            tried.append([name, src, "形态不合格（裸 sid / 占位符 / 含空格 / 超 32 字）⇒ 摘要侧必判死信"])
            continue
        d = _seat_send_resolve(name)
        got = str((d or {}).get("sid") or "")
        if d and got == sid:
            return {"to": name, "verified": True, "kind": "seat_label", "source": src,
                    "why": "回路校验通过：%s → %s（与目标会话一致）" % (name, sid),
                    "tried": tried}
        tried.append([name, src, "解析到 %s ≠ 目标 %s" % (got or "无", sid)])
    return {"to": sid, "verified": False, "kind": "session_id", "source": "",
            "why": ("无可解析收件人名（%d 个候选全部未通过回路校验）⇒ 退回裸 session-id；"
                    "直投仍可送达，但**一旦降级 defer 就会在摘要侧被判 unresolvable_to 死信**"
                    % len(tried)),
            "tried": tried}


def delivery_mode():
    """本次投递口径。**派单默认直投**（D-1 ②：实时派单必须能立刻叫醒人）。

    ★ 2026-12-01 根因链条里的第二段：`defer` 原本是默认 ⇒ 就算 to 解析成功，
      派单也要在摘要队列里等最多 30 分钟。实时派单等不起。
      ⇒ 缺省 direct；defer 只能**显式**降级（env DISPATCH_DELIVERY / --delivery defer），
        且降级时队列事件必须写 ev=deferred（不再冒充 delivered）。
    """
    m = (os.environ.get("DISPATCH_DELIVERY") or "direct").strip().lower()
    return m if m in ("direct", "defer") else "direct"


def deliver(it):
    """投递 = 真的让对方起一个 turn，并**带回 ack 凭据**。

    2026-11-25 DP：原来这里只往 storages/session-mail 追加一行就当成功——
    那是"信投进信箱"，不是"对方接单"。判据③要求 ack = 目标会话真的产生该 task 的 turn，
    所以改走 tools/ag-chat.py（它用 turn 计数判 replied/acked_running/not_acked/cannot_start），
    成功时把 chat_id 落进事件；只有在 ag-chat 不可用时才退回信箱，并标 via=mailbox（不冒充 ack）。
    返回 (ok, info)；失败时 info={"err": 原因, "rc": 协议返回码}（ag-chat 协议 rc=3 = not_acked
    = 目标会话活着但没在窗口内起 turn，**不是失败**，TSK-DEL-0570 ①；信箱兜底失败无 rc 字段）。

    ★ D-1（TSK-GRV-0354）：成功分支额外带回投递**证据**——
      `real`（真投/真叫醒）、`delivered_real`、`acked`、`chat_state`、`delivery`。
      调用方必须按 `real` 决定写 ev=delivered 还是 ev=deferred；**不许**按 rc∈{0,2} 写 delivered。
    """
    sid = it.get("session_id")
    if not sid:
        return False, {"err": "无 session_id（只能用 target_seat，需要席位→会话映射）"}
    bad = target_unresolved(sid)   # AC6 同源口径：不存在/已归档 ⇒ 拒投，绝不写幽灵信箱
    if bad:
        return False, {"err": bad}
    # ★★ D-1 根因（TSK-GRV-0354）：**不许把裸 session-id 当 `--to`**。
    #   裸 sid 会被 ag-chat 原样写进摘要队列 ⇒ flash 侧 `_resolvable_to()` 判 unresolvable_to
    #   ⇒ 死信出队（台账 43 条死信里 39 条 to 是裸 sid）。所以先反查成可解析收件人名。
    rcpt = resolve_recipient(sid, it)
    to = rcpt["to"]
    if not rcpt["verified"]:
        print("  [deliver] ⚠️ %s：%s" % (sid, rcpt["why"]), file=sys.stderr)
    text = it.get("note") or f"派单 {it.get('task_id')}（dispatch-poll 自动派发）"
    text = f"[dispatch {it.get('task_id')}] {text}"
    # 2026-11-25 总裁 14:32：「陈正齐收到的信息里没有如何回执的要求」——派单走了接口，
    # 但正文没告诉收单方交什么、交给谁、不交会怎样。回执契约由 receipt-footer 统一生成。
    try:
        import importlib.util as _iu
        _sp = _iu.spec_from_file_location("_rf", os.path.join(BASE, "tools", "receipt-footer.py"))
        _rf = _iu.module_from_spec(_sp); _sp.loader.exec_module(_rf)
        if os.environ.get("NO_RECEIPT_FOOTER"):     # 故障注入缝隙（判据反例用）
            raise RuntimeError("injected: receipt footer disabled")
        text = _rf.with_footer(text, it.get("task_id"), origin=it.get("origin") or "", ag=None)
    except Exception as _e:                                     # noqa: BLE001
        print("  [deliver] ⚠️ 回执脚注生成失败（不阻断投递）：%s" % _e, file=sys.stderr)
    agchat = AGCHAT
    _mode = delivery_mode()      # 提前算好：异常分支的回执里也要写清本次口径
    if os.path.exists(agchat):
        try:
            # 2026-11-25：ag-chat 的 --by 改为必须能解析出本会话身份后（陈克劳审计缺陷 1），
            # 本调度器是 systemd timer，没有 DSH_SESSION_ID ⇒ 解析不到 ⇒ 全部 rc=4 cannot_start。
            # 症状：STEP0-HEARTBEAT 从 rc=3 变 rc=4，心跳静默断掉 20 分钟。
            # 调度器不是某个 AG，是系统进程，必须**显式**声明身份，不能靠环境猜、也不许默认冒名。
            # TSK-DEL-0570 ②：窗口用 ACK_WAIT（DISPATCH_ACK_WAIT 可配，默认 5），不再硬编码。
            # ★ 2026-12-01T06:3x：我把 `--delivery` 改成**必填无默认**后，这里漏改 ⇒ rc=14
            #   ⇒ 应投 1/实投 0/失败 1，dispatch-poll 连续 failed（这就是"改契约不扫全调用点"的代价）。
            # ★★ D-1 ②（TSK-GRV-0354）：缺省口径从 defer 改为 **direct** ——实时派单必须能立刻叫醒人。
            #   defer 只作显式降级（DISPATCH_DELIVERY=defer / --delivery defer），
            #   降级时 once() 写 ev=deferred（不再冒充 delivered）。
            r = subprocess.run([sys.executable, agchat, "send", "--to", to, "--wait", str(ACK_WAIT),
                                "--delivery", _mode,
                                "--by", "dispatch-check", "--text", text],
                               capture_output=True, text=True, timeout=180)
            out = (r.stdout or "").strip().splitlines()
            info = {}
            for line in reversed(out):
                line = line.strip()
                if line.startswith("{"):
                    try:
                        info = json.loads(line)
                        break
                    except Exception:
                        continue
            code = info.get("code", r.returncode)
            if code in (0, 2):
                # ★★ D-1（TSK-GRV-0354）：rc∈{0,2} 只是"协议上受理了"，**不等于投到**。
                #   缺省 --delivery defer ⇒ ag-chat 把这条塞进 30 分钟摘要队列（state=deferred,
                #   delivered_real=false），目标**根本没被唤醒**；旧代码在这里照样返回 ok=True，
                #   once() 于是写 ev=delivered —— 这就是「已投」是假投的根。
                #   现在把台账证据读回来，真假由 chats.jsonl 判，不由调用方的参数自证。
                ev = delivery_evidence(chats_last().get(info.get("chat_id")), _mode, proto=info)
                return True, {"chat_id": info.get("chat_id"), "ack": info.get("state"),
                              "via": "ag-chat", "rc": code, "to": to, "recipient": rcpt, **ev}
            # TSK-DEL-0570 ①：把协议返回码带回去——rc=3（not_acked，目标会话睡着）不是失败，
            # 由 once() 记 waiting 而不是 failed；rc=4/无 rc 才是真失败。
            # 「叫不醒」和「叫不动」是两件事（VP 2026-11-27），不许在 err 字符串里混。
            return False, {"err": "rc=%s %s" % (code, info.get("state") or info.get("error") or "未接单"),
                           "via": "ag-chat", "rc": code, "to": to, "recipient": rcpt,
                           "delivery": _mode, "chat_id": info.get("chat_id")}
        except subprocess.TimeoutExpired:
            return False, {"err": "ag-chat 超时（对方未在窗口内起 turn）", "via": "ag-chat",
                           "to": to, "recipient": rcpt, "delivery": _mode}
        except Exception as e:                                     # noqa: BLE001
            return False, {"err": f"ag-chat 异常 {e}", "via": "ag-chat",
                           "to": to, "recipient": rcpt, "delivery": _mode}
    # 兜底：没有 ag-chat 就直接失败——**不许**用"信投进信箱"冒充接单。
    # 2026-11-25 DP（陈正齐 12:53 抓到的真缺陷）：原兜底写信箱后返回 ok=True / ack=unverified，
    # 事件照样记 delivered，于是判据③又能被"未确证的投递"满足。现在显式失败，让它红。
    return False, {"err": "E_NO_AGCHAT：%s 不可用，未确证接单前不写 delivered" % AGCHAT,
                   "via": "none"}


def append(ev):
    os.makedirs(os.path.dirname(QUEUE), exist_ok=True)
    with open(QUEUE, "a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def oneline(items, events):
    b = {"queued": 0, "delivered": 0, "failed": 0, "dead_target": 0, "abandoned": 0}
    for it in items.values():
        b[it["status"]] = b.get(it["status"], 0) + 1
    nowdt = datetime.now(TZ); stale = 0
    for it in items.values():
        if it["status"] != "queued":
            continue
        try:
            if (nowdt - datetime.fromisoformat(it["enqueued_at"])).total_seconds() / 60 >= STALE_MIN:
                stale += 1
        except Exception:
            pass
    print(f"dispatch queued={b['queued']} delivered={b['delivered']} failed={b['failed']} "
          f"dead={b['dead_target']} abandoned={b.get('abandoned', 0)} waiting={b.get('waiting', 0)} "
          f"stale={stale} threshold={STALE_MIN}min")


def status(items, events):
    # TSK-DEL-0570 ⑫：告警口径区分「还在重试」(failed/dead_target，红) 与「已放弃」(abandoned，不红)；
    # waiting（目标睡着）同样不进告警。bad 只数 failed + dead_target。
    buckets = {"queued": [], "delivered": [], "failed": [], "dead_target": [],
               "abandoned": [], "waiting": []}
    for it in items.values():
        buckets.setdefault(it["status"], []).append(it)
    stale = []
    nowdt = datetime.now(TZ)
    for it in buckets["queued"]:
        try:
            age = (nowdt - datetime.fromisoformat(it["enqueued_at"])).total_seconds() / 60
        except Exception:
            age = -1
        if age >= STALE_MIN:
            stale.append((it, round(age)))
    # 僵尸 run（AC-6）：终态但没回收 ⇒ 调度器看不见成果，必须在状态里出现
    zom = []
    try:
        # RUN 表也是 append-only：**同一个 run_id 有多行**，只有最后一行才是现状。
        # 首版直接扫裸行 ⇒ 把"先前那行还没回收、后面那行已回收"的 run 全算成僵尸（实测虚报 39 条）。
        cur = {}
        for line in open(RUNS, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            rid = r.get("run_id") or r.get("id")
            if rid:
                cur[rid] = r
        for rid, r in cur.items():
            # ★ D-4（TSK-GRV-0354）：只数 completed/failed/timeout/cancelled 会在异常态下报
            #   「僵尸=0」—— unknown / cannot_start / ended_no_output / ack_timeout 同样是
            #   「已判定未回收」，必须一起看得见（与 run-layer.py status 的口径一致）。
            if r.get("state") in ("completed", "failed", "timeout", "cancelled",
                                  "cannot_start", "ended_no_output", "unknown",
                                  "ack_timeout") and not r.get("reaped_at"):
                zom.append("%s(%s)" % (rid, r.get("state")))
    except Exception:
        pass
    print(f"队列 {QUEUE}")
    print(f"  🧟 僵尸 run（终态未回收）={len(zom)}" + (("：" + ",".join(map(str, zom[:5]))) if zom else ""))
    print(f"  应投(queued)={len(buckets['queued'])} 已投(delivered)={len(buckets['delivered'])} "
          f"失败(failed)={len(buckets['failed'])} 死目标(dead_target)={len(buckets['dead_target'])} "
          f"放弃(abandoned)={len(buckets['abandoned'])} 等待(waiting)={len(buckets['waiting'])}")
    wide = [(i, round(age)) for i, age in stale] if stale else []
    for it, age in wide[:10]:
        print(f"  ⏰ 滞留 {age}min  {it['task_id']} → {it.get('target_seat') or it.get('session_id')}")
    for it in buckets["failed"][:5]:
        print(f"  ❌ {it['task_id']} attempts={it['attempts']} {it['last_error']}")
    for it in buckets["dead_target"][:5]:
        print(f"  💀 {it['task_id']} {it['last_error']}")
    for it in buckets["abandoned"][:5]:
        print(f"  💤 {it['task_id']} attempts={it['attempts']} {it['last_error']}（已放弃，不再进告警）")
    bad = len(buckets["failed"]) + len(buckets["dead_target"])
    if bad or wide:
        print(f"  ⚠️ 需要处理：失败/死目标 {bad} 条，滞留超 {STALE_MIN}min {len(wide)} 条")
    return bad + len(wide)


def once(dry_run=False):
    n_skipped_suppressed = 0
    n_route_rc = 0          # STEP0/TSK-GRV-0358：调度器路由不可用 ⇒ 本轮 rc≠0（fail-closed）
    # ① 周期任务到期 ⇒ 先入队（登记表是磁盘真源，所以换会话/重启都不会丢）
    try:
        schedule_fire(dry_run)
    except SchedRouteError as e:
        n_route_rc = e.rc
        print("❌ %s：%s" % (e.code, e.message), file=sys.stderr)
        print("  [schedule] 本轮周期单**没有入队**（调度器路由不可用，fail-closed，不回落默认席位）",
              file=sys.stderr)
    except Exception as e:
        print("  [schedule] 触发失败：%s" % e, file=sys.stderr)
    # ② 终态 run 自动回收：不回收 = 调度器看不见成果（原来只有人手工调 run_reap 才收）
    if not dry_run:
        try:
            import subprocess
            r = subprocess.run([sys.executable, os.path.join(BASE, "tools/run-layer.py"), "reap"],
                               capture_output=True, text=True, timeout=120)
            if r.returncode == 0 and "\"reaped\": 0" not in (r.stdout or ""):
                print("  [reap] %s" % (r.stdout or "").strip()[:120])
        except Exception as e:
            print("  [reap] 回收失败：%s" % e, file=sys.stderr)
    events = load_events()
    items = fold(events)
    n_should = n_ok = n_fail = 0
    n_wait = 0
    n_deferred = 0          # D-1：进摘要队列（没唤醒目标）—— 计"延后"，不计"已投"
    n_held = 0              # D-1：同指纹已在摘要队列窗口内，本 tick 不重复投
    n_abandoned_written = 0
    new_dead = 0
    for it in items.values():
        # 死目标每轮复核：会话活过来 ⇒ 重新入队；仍死 ⇒ 记一轮 dead_target（用于连续轮数判定）
        if it["status"] == "dead_target":
            st2 = session_state(it.get("session_id"))
            if st2 == "alive":
                if not dry_run:
                    append({"ev": "enqueue", "task_id": it["task_id"], "target_seat": it.get("target_seat"),
                            "session_id": it.get("session_id"), "spec_hash": it.get("spec_hash"),
                            "note": "会话已复活，重新入队", "ts": now()})
                    print(f"  [revive] {it['task_id']} 会话已恢复，重新入队")
            elif not dry_run:
                append({"ev": "dead_target", "task_id": it["task_id"], "attempts": it["attempts"],
                        "last_error": f"目标会话 {st2}（连续第 {dead_rounds(events, it['task_id']) + 1} 轮）",
                        "session_id": it.get("session_id"), "target_seat": it.get("target_seat"), "ts": now()})
            continue
        # TSK-DEL-0570 ①：waiting（目标睡着）也要参与下轮流转——「叫不醒」不是「叫不动」，
        # 目标醒来后下一 tick 必须能投成，所以 waiting 在可派集合里。
        if it["status"] not in ("queued", "failed", "waiting"):
            continue
        # ★ 2026-12-02 03:0x（实测 --once 每轮都在"投" TSK-NOSUCH-* / TSK-A16 这类夹具单）：
        #   幽灵单在**入队口**已拦（E_TASK_PHANTOM），但历史队列里残留的行每 tick 都被当成
        #   "待投"，白跑投递、把指标搅浑（应投 7 / 实投 2 / 等待 4）。台账里没有这张单 ⇒
        #   这一行是**无主残留**，直接作废（append cancelled），不再参与投递。
        #   注意：只在台账可读时判定；台账读不到 ≠ 没有这张单（看不见 ≠ 不存在）。
        # ★ 03:2x（自查）：这条作废规则**只能在生产台账下生效**。判据件用假 task_id（T2-1/HB-S12/T-S13）
        #   跑沙箱队列，若按"台账里没有"作废，会连它们一起掐掉 ⇒ STEP2 判据 8 条假红（实测）。
        #   夹具的口径早已定过：夹具整条链隔离，不参与生产侧的"无主残留"判定。
        #   判据件只隔离 QUEUE（REGISTRY 仍是生产路径）⇒ 单看台账不够，**队列也必须是生产队列**，
        #   两条都为真才做"无主残留"判定（整链生产 = 真生产；任一被指向 /tmp = 夹具）。
        _prod_reg_for_cancel = os.path.join(BASE, "data/task-registry.jsonl")
        _prod_queue_for_cancel = os.path.join(BASE, "data/dispatch/queue.jsonl")
        _on_prod_ledger = (os.path.abspath(REGISTRY) == os.path.abspath(_prod_reg_for_cancel)
                           and os.path.abspath(QUEUE) == os.path.abspath(_prod_queue_for_cancel))
        if not dry_run and _on_prod_ledger and it["status"] in ("queued", "waiting", "failed"):
            try:
                _rst, _ = registry_task_status(it["task_id"])
            except Exception:
                _rst = "unknown"
            # ★ 03:1x 自查抓到的**过度作废**：`STEP0-HEARTBEAT` 是**周期登记表**里的任务，
            #   不是台账卡 ⇒ 我第一版规则把它当"无主残留"作废了，等于亲手掐掉心跳。
            #   口径：周期任务的身份证在登记表（判据②的真源），不在台账。两处都没有才算幽灵。
            try:
                _sched_ids = {e.get("task_id") for e in load_schedule() if e.get("task_id")}
            except Exception:
                _sched_ids = None          # 登记表读不到 ⇒ 不判（看不见 ≠ 不存在）
            _is_scheduled = (_sched_ids is None) or (it["task_id"] in _sched_ids)
            _last_ev = None
            for _e in events:
                if _e.get("task_id") == it["task_id"]:
                    _last_ev = _e.get("ev")
            if _last_ev == "cancelled":
                continue            # 幂等：已经作废过，不要每 tick 再写一条（防 288 行/天）
            if _rst is None and not _is_scheduled:
                append({"ev": "cancelled", "task_id": it["task_id"],
                        "session_id": it.get("session_id"), "target_seat": it.get("target_seat"),
                        "reason": "E_TASK_PHANTOM_SKIP",
                        "last_error": "台账里查不到该 task_id ⇒ 无主残留队列行，作废（不再投递）",
                        "ts": now()})
                n_abandoned_written += 1
                print("  [cancel] %s 台账无此单 ⇒ 作废队列残留行（不投递）" % it["task_id"])
                continue
        # TSK-DEL-0570 ④：failed 且重试上限到达 ⇒ **必须写** abandoned 终态事件（幂等）。
        # 「放弃」不写进数据 ⇒「失败」永远读成「待重试」（VP 2026-11-27 口径）；旧代码这里
        # 直接 continue，就是 0568 静默放弃的根因：attempts=3、末事件 failed，全表查不到「放弃」。
        if it["status"] == "failed" and it["attempts"] >= MAX_ATTEMPTS:
            _evs = [e for e in events if e.get("task_id") == it["task_id"]]
            if not (_evs and _evs[-1].get("ev") == "abandoned"):
                if not dry_run:
                    append({"ev": "abandoned", "task_id": it["task_id"], "attempts": it["attempts"],
                            "last_error": "重试上限到达（attempts=%d/%d），放弃：TSK-DEL-0570 ④" % (it["attempts"], MAX_ATTEMPTS),
                            "session_id": it.get("session_id"), "target_seat": it.get("target_seat"), "ts": now()})
                    n_abandoned_written += 1
                print(f"  [abandoned] {it['task_id']} 重试耗尽（attempts={it['attempts']}）→ abandoned（不再进告警，历史保留）")
            continue
        n_should += 1
        if already_delivered(events, it):
            # 2026-11-25 DP（陈正齐 13:31 N6）：skipped 改成非终态后不收敛——重新入队把 status 拉回
            # queued，跳过又不改状态 ⇒ 每跳（timer 5min）追加一条 skipped，单张单 288 行/天且永远 queued。
            # 收敛办法：该 task 最后一条事件已经是 skipped 就不再写（幂等的幂等）。
            _last = [e for e in events if e.get("task_id") == it["task_id"]]
            if _last and _last[-1].get("ev") == "skipped":
                n_skipped_suppressed += 1
                continue
            if not dry_run:
                # 2026-11-25 DP（陈正齐 13:17）：这里**没有投递**，却写 ev=delivered ⇒ 一词双义第 21 例。
                # 语义：这次没投（幂等跳过）。用 skipped，且 skipped 不进 EV_TO_STATUS（不改状态、
                # 不覆盖已有的 delivered 终态），"delivered 条数"因此只统计真投递。
                append({"ev": "skipped", "task_id": it["task_id"], "attempts": it["attempts"],
                        "session_id": it.get("session_id"), "target_seat": it.get("target_seat"),
                        "spec_hash": it.get("spec_hash"), "ts": now(), "note": "指纹已投，跳过（幂等）"})
            continue
        if not it.get("session_id"):
            sid_auto = seat_index().get(it.get("target_seat")) or seat_index().get(str(it.get("target_seat") or "").lower())
            if sid_auto:
                it["session_id"] = sid_auto
                if not dry_run:
                    append({"ev": "enqueue", "task_id": it["task_id"], "target_seat": it.get("target_seat"),
                            "session_id": sid_auto, "spec_hash": it.get("spec_hash"),
                            "note": "入队时缺 session_id，投递前按 roster 自动解析", "ts": now()})
                print(f"  [resolve] {it['task_id']} 缺 session_id → 按席位解析为 {sid_auto[:20]}…")
        st = session_state(it.get("session_id"))
        if st != "alive":
            n_fail += 1
            new_dead += 1
            err = f"目标会话 {st}（{it.get('session_id')}）"
            if not dry_run:
                append({"ev": "dead_target", "task_id": it["task_id"], "attempts": it["attempts"] + 1,
                        "last_error": err, "session_id": it.get("session_id"),
                        "target_seat": it.get("target_seat"), "ts": now()})
            continue
        if dry_run:
            print(f"  [dry-run] 会投 {it['task_id']} → {it.get('session_id')}")
            n_ok += 1
            continue
        # D-1：同指纹刚进过摘要队列（DEFER_HOLD_MIN 内）⇒ 本 tick 不重复投，等 flush 合并。
        #   （以前 defer 被记成 delivered ⇒ 这里永远不会命中；现在 defer 不再"终结"，必须自己防重复。）
        _dfr = recent_deferred(events, it)
        if _dfr is not None:
            n_held += 1
            if not dry_run:
                print(f"  [deferred-hold] {it['task_id']} 已于 {_dfr.get('ts')} 进摘要队列"
                      f"（{DEFER_HOLD_MIN} 分钟内不重复投）")
            continue
        ok, info = deliver(it)
        if ok and info.get("real"):
            # 真投：delivered_real=true 或有 acked 证据（目标真起过 turn / 回过话）
            n_ok += 1
            append({"ev": "delivered", "task_id": it["task_id"], "attempts": it["attempts"] + 1,
                    "session_id": it.get("session_id"), "target_seat": it.get("target_seat"),
                    "spec_hash": it.get("spec_hash"), "chat_id": info.get("chat_id"),
                    "ack": info.get("ack"), "via": info.get("via"),
                    "delivered_real": bool(info.get("delivered_real")),
                    "acked": bool(info.get("acked")), "chat_state": info.get("chat_state"),
                    "evidence_source": info.get("evidence_source"),
                    "delivery": info.get("delivery"), **recipient_fields(info), "ts": now()})
        elif ok:
            # ★★ D-1（TSK-GRV-0354）：协议受理了但**没叫醒目标**（缺省 defer ⇒ 进 30 分钟摘要队列）。
            #   必须写成 ev=deferred + delivered_real=false + delivery=defer，
            #   旧代码在这里写 ev=delivered 就是「已投」假投（queue.jsonl 说 delivered，
            #   chats.jsonl 说 deferred，两个台账打架）。
            #   它**不终结**：等 ag-chat-digest-flush 合并投出去；本 tick 计"延后"不计"已投"。
            n_deferred += 1
            append({"ev": "deferred", "task_id": it["task_id"], "attempts": it["attempts"] + 1,
                    "session_id": it.get("session_id"), "target_seat": it.get("target_seat"),
                    "spec_hash": it.get("spec_hash"), "chat_id": info.get("chat_id"),
                    "ack": info.get("ack"), "via": info.get("via"), "rc": info.get("rc"),
                    "delivered_real": False, "acked": bool(info.get("acked")),
                    "chat_state": info.get("chat_state"),
                    "delivery": info.get("delivery") or "defer",
                    **recipient_fields(info),
                    "digest_queue": DIGEST,
                    "note": ("投递被合并且未唤醒目标：state=%s ⇒ 由 ag-chat-digest-flush 按收件人合并投"
                             "（不是已投，也不是失败）" % (info.get("chat_state") or "?")),
                    "ts": now()})
            print(f"  [deferred] {it['task_id']} 进摘要队列（chat_state={info.get('chat_state')}，未唤醒目标）")
        else:
            _err = (info or {}).get("err") or str(info)
            # 2026-11-25 DP：目标**正在跑**时 ag-chat 给 not_acked（它醒着但起不了新 turn）。
            # 对周期心跳这类"证明调度器活着"的投递，这不是故障；而把它记 failed 会让 STEP0
            # 天天红（实测 14:40–15:29 连 6 次），且每次重试都白花 token。
            # 记法：ev=delivered + ack=deferred_busy（消息确实进了信箱，"没起 turn"如实写在 ack 里），
            # 不冒充 replied、也不当成 failed。目标**没在跑**时仍按 failed 记。
            # ★ 03:1x（实测 STEP0-HEARTBEAT 每 tick 都记 failed: rc=10 self_addressed）：
            #   周期单的收件人是**调度器本人**时，ag-chat 返回 rc=10 self_addressed（没投、也不需要投）。
            #   这不是故障 —— `emit_scheduler_event` 早就按 no-op 处理，但 `once()` 这条腿漏了，
            #   于是心跳每轮记一次失败、每轮重试。口径同前：自我寻址 ⇒ deferred + ack=self_addressed。
            if "self_addressed" in str(_err):
                n_deferred += 1
                append({"ev": "deferred", "task_id": it["task_id"], "attempts": it["attempts"],
                        "session_id": it.get("session_id"), "target_seat": it.get("target_seat"),
                        "spec_hash": it.get("spec_hash"), "ack": "self_addressed",
                        "delivered_real": False, "delivery": "none",
                        "note": "收件人=调度器本人 ⇒ 自我寻址，无需投递（不是失败）", "ts": now()})
                print("  [self] %s 收件人即调度器本人 ⇒ no-op（不记 failed）" % it["task_id"])
                continue
            _busy = False
            try:
                _sid0 = it.get("session_id")
                # session_state 只有 alive/dead 两值（实测），真正"在跑"要看 not_acked + alive + 周期单
                _periodic = str(it.get("spec_hash") or "").startswith("cycle-") or "周期触发" in str(it.get("note") or "")
                _busy = ("not_acked" in _err) and bool(_sid0) \
                    and session_state(_sid0) in ("alive", "running") and _periodic
            except Exception:                                   # noqa: BLE001
                _busy = False
            if _busy:
                # ★ D-1（TSK-GRV-0354）：这里**没有起 turn**，旧代码却写 ev=delivered
                #   （只靠 ack=deferred_busy 说明），与"已投"同形 ⇒ 判据看不见。
                #   现在写 ev=deferred（delivered_real=false + delivery=mailbox）：
                #   "信进了信箱、人没被叫醒"是事实，不是 delivered。
                n_deferred += 1
                append({"ev": "deferred", "task_id": it["task_id"], "attempts": it["attempts"] + 1,
                        "session_id": it.get("session_id"), "target_seat": it.get("target_seat"),
                        "spec_hash": it.get("spec_hash"), "ack": "deferred_busy",
                        "delivered_real": False, "delivery": "mailbox",
                        **recipient_fields(info),
                        "note": "周期单：目标会话 alive 但本轮未起 turn（not_acked）⇒ 信进信箱未唤醒，不算故障、不算已投",
                        "ts": now()})
            elif (info or {}).get("rc") == 3:
                # TSK-DEL-0570 ①（VP：「叫不醒」和「叫不动」是两件事）：
                # ag-chat rc=3 = not_acked = 目标会话活着但没在 ACK 窗口内起 turn（睡着了）。
                # 这不是失败：不计 failed、不进告警、**不消耗重试预算**（attempts 不增）；
                # 下一轮继续叫，目标醒来 ⇒ 下一 tick 投成（delivered）。
                # 收敛：该 task 最后一条事件已是 waiting 就不重复写（N6 同款，防 288 行/天）。
                n_wait += 1
                _evs = [e for e in events if e.get("task_id") == it["task_id"]]
                if not (_evs and _evs[-1].get("ev") == "waiting"):
                    append({"ev": "waiting", "task_id": it["task_id"], "attempts": it["attempts"],
                            "last_error": "not_acked (target asleep, rc=3)：目标会话未醒，非失败，下轮重试",
                            "session_id": it.get("session_id"), "target_seat": it.get("target_seat"),
                            "spec_hash": it.get("spec_hash"),
                            "delivery": (info or {}).get("delivery") or "direct",
                            **recipient_fields(info), "ts": now()})
                print(f"  [waiting] {it['task_id']} 目标会话未醒（rc=3 not_acked），等待中，不计失败")
            else:
                n_fail += 1
                append({"ev": "failed", "task_id": it["task_id"], "attempts": it["attempts"] + 1,
                        "last_error": _err,
                        "session_id": it.get("session_id"),
                        "target_seat": it.get("target_seat"), "ts": now()})
    if not dry_run:
        events = load_events()
        for it in fold(events).values():
            if it["status"] != "dead_target":
                continue
            r = dead_rounds(events, it["task_id"])
            if r >= ESCALATE_ROUNDS:
                print(f"  [escalate] {it['task_id']} 连续 {r} 轮死 → {escalate(it['task_id'], it.get('last_error'), r)}")
    try:
        cand = [] if dry_run else reconcile_report(load_events())
        if cand:
            _unres = [c["task_id"] for c in cand if c.get("reason")]
            _ok = [c["task_id"] for c in cand if not c.get("reason")]
            print("  [reconcile] %d 单 in_progress 却无派单事件、也无 RUN：可补派 %s%s"
                  % (len(cand), "、".join(_ok[:6]) or "无",
                     ("；owner 无会话（派不出去，需先建会话）：" + "、".join(_unres[:6])) if _unres else ""))
            if os.environ.get("DISPATCH_RECONCILE_ENQUEUE") == "1":
                for c in cand:
                    append({"ev": "enqueue", "task_id": c["task_id"], "target_seat": c["seat"],
                            "note": "reconcile: in_progress 无派单无 RUN，自动补派", "ts": now()})
                print("  [reconcile] 已补入队 %d 单（DISPATCH_RECONCILE_ENQUEUE=1）" % len(cand))
            else:
                print("  [reconcile] 只报告不动队列（要补派需 DISPATCH_RECONCILE_ENQUEUE=1，由 VP 定）")
    except Exception as e:                                         # noqa: BLE001
        print("  [reconcile] 对账失败：%s" % e, file=sys.stderr)
    print(f"[dispatch-poll] 应投 {n_should} / 实投 {n_ok} / 延后(未唤醒) {n_deferred} / "
          f"延后保持 {n_held} / 失败 {n_fail} / 等待 {n_wait} / "
          f"新增放弃 {n_abandoned_written} / 新增死目标 {new_dead}"
          + ("（dry-run）" if dry_run else ""))
    if n_route_rc:
        return n_route_rc          # 调度器路由坏掉必须让调用方看见 rc≠0，不许装成正常
    return 0 if (n_fail == 0 and new_dead == 0) else 1


AGCHAT = os.environ.get("DISPATCH_AGCHAT") or os.path.join(BASE, "tools/ag-chat.py")
# ★ 2026-12-04 18:2x（CTO chat-20261204-180119-257d97）：「已投递集合」落盘件 —— 调度事件的
#   投递幂等账。append-only 一行一次真投递，键见 sched_event_key()。夹具用 SCHED_EVENT_LEDGER 覆盖。
SCHED_EVENT_LEDGER = (os.environ.get("SCHED_EVENT_LEDGER")
                      or os.path.join(BASE, "data/dispatch/sched-event-delivered.jsonl"))
RUNS_PATH = os.environ.get("RUN_LAYER_RUNS") or os.path.join(BASE, "data/dispatch/runs.jsonl")


def reconcile_report(events=None, registry=None, runs_path=None):
    """对账：台账 in_progress 但**既无派单事件、也无 RUN** 的单 —— 自动化看不见它，它也不报错。

    2026-11-25 DP（sched-health 5×NO_RUN 的根因）：autopick 只挑 status==open，
    所以一旦单子被推成 in_progress 却没生成派单事件，自动派发永远跳过它，
    只有 sched-health 事后报 NO_RUN。这里先做**只读对账**：只报告、不动队列。
    真要补派，需显式 DISPATCH_RECONCILE_ENQUEUE=1（默认关，编排策略由 VP 定）。
    """
    events = events if events is not None else load_events()
    items = fold(events)
    try:
        rows = []
        with open(registry or REGISTRY, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
    except FileNotFoundError:
        return []
    latest = {}
    for r in rows:
        if r.get("id"):
            latest[r["id"]] = r
    ran = set()
    try:
        with open(runs_path or RUNS_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        rr = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if rr.get("task"):
                        ran.add(rr["task"])
    except FileNotFoundError:
        pass
    out = []
    for tid, r in latest.items():
        if str(r.get("status")) != "in_progress":
            continue
        if (r.get("blocked_by") or []):
            continue
        if tid in items or tid in ran:
            continue
        if not seat_index().get(r.get("owner_seat")):
            # 不静默丢弃：owner 无会话的单必须显式记账，否则"派不出去"看起来像"没事"
            out.append({"task_id": tid, "seat": r.get("owner_seat"), "reason": "E_SEAT_UNRESOLVED"})
            continue
        out.append({"task_id": tid, "seat": r.get("owner_seat"), "reason": ""})
    return out


def dead_rounds(events, tid):
    """连续 dead_target 轮数（遇到 delivered/failed 归零）。"""
    n = 0
    for e in events:
        if e.get("task_id") != tid:
            continue
        if e.get("ev") == "dead_target":
            n += 1
        elif e.get("ev") in ("delivered", "failed"):
            n = 0
    return n


def escalate(tid, err, rounds):
    """连续 N 轮仍死 ⇒ 进 VP 的 triage 候选（不是总裁台）。去重：同 task 同 reason 只写一次。"""
    try:
        with open(TRIAGE, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if e.get("task_id") == tid and e.get("reason") == "dispatch_dead_rounds":
                    return "已升级过（去重）"
    except FileNotFoundError:
        pass
    os.makedirs(os.path.dirname(TRIAGE), exist_ok=True)
    row = {"task_id": tid, "status": "dispatch_dead", "owner": "VP", "age_h": None,
           "reason": "dispatch_dead_rounds", "detail": f"连续 {rounds} 轮 dead_target：{err}",
           "adjudication": "pending", "queued_at": now(), "source": "dispatch-poll"}
    with open(TRIAGE, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return "已升级到 VP triage"


def notify_vp(summary):
    """失败摘要进 VP 信箱；同类通知 15min 内最多一条（防刷屏）。"""
    try:
        if os.path.exists(NOTIFY_STAMP):
            age = time.time() - os.path.getmtime(NOTIFY_STAMP)
            if age < NOTIFY_MIN * 60:
                return f"静默（{NOTIFY_MIN}min 内已通知过，剩 {int(NOTIFY_MIN*60-age)}s）"
    except OSError:
        pass
    os.makedirs(MAIL_DIR, exist_ok=True)
    path = os.path.join(MAIL_DIR, f"{VP_SESSION}.jsonl")
    msg = {"id": f"dispatch-alert-{int(time.time()*1000)}", "from": "dispatch-poll",
           "to": VP_SESSION, "tag": "dispatch-alert",
           "ts": now(), "text": "[调度告警·DP] " + summary + "\n（运维层告警，不是待裁项；处理人：DP/VP）"}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(msg, ensure_ascii=False) + "\n")
    open(NOTIFY_STAMP, "w", encoding="utf-8").write(now())
    return "已发 VP 信箱"


ROSTER = os.environ.get("DISPATCH_ROSTER") or os.path.join(BASE, "config/dispatch/roster.json")
ADJ_VALUES = ("dispatch", "hold", "close", "reject", "rerun")  # rerun=退回提出者按新口径重核（VP 00:27 要求）


# ── STEP0（TSK-GRV-0358）：调度事件收件人 = config/dispatch/scheduler.json 的 active_scheduler ──
# 病根（实测 2026-12-01）：scheduler-designate.py 写的登记表**除自己外无人读** ⇒
#   「能指定某个 AG 当调度器」是真的，「调度事件发给它」是假的（grep 全 tools/ 只有 designate 自己读）。
# 本文件的口径（三条，缺一即判红）：
#   ① 收件人**只从登记表读**（active_scheduler.seat）—— 本文件里不许出现任何具体席位名；
#   ② fail-closed：表缺失 / 无 active_scheduler / 不在编制表 / 席解析不到会话 / 信道 delivery
#      不合法 ⇒ SchedRouteError（rc=71..75），调用方 rc≠0 且**不落队列**，
#      **绝不**回落到硬编码席位静默继续（那正是"能指定但不生效"的老病）；
#   ③ 换调度器只改登记表（scheduler-designate --set），代码零改动即生效。
SCHEDULER_CFG = os.environ.get("DISPATCH_SCHEDULER_CFG") or os.path.join(BASE, "config/dispatch/scheduler.json")
SCHED_DELIVERIES = ("direct", "defer")
SCHED_RC = {"cfg": 71, "roster": 72, "seat": 73, "channel": 74, "send": 75}
SCHED_EVENT_MARK = "[调度事件]"


class SchedRouteError(Exception):
    """调度事件路由不可用（fail-closed）。rc 见 SCHED_RC，调用方必须把它透出去当进程退出码。"""

    def __init__(self, rc, code, message, extra=None):
        super().__init__(message)
        self.rc, self.code, self.message, self.extra = rc, code, message, extra or {}


def _sched_fail(rc, code, message, **extra):
    raise SchedRouteError(rc, code, message, extra)


def _roster_keys():
    """编制表的可接单键（id/name/seat）→ 条目。**读不到编制表也判红**（不许当成"都在表内"）。"""
    try:
        with open(ROSTER, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        _sched_fail(SCHED_RC["roster"], "E_SCHEDULER_ROSTER_MISSING",
                    "编制表不存在：%s ⇒ 无法判定调度器是否在编（fail-closed，不猜）" % ROSTER)
    except Exception as e:                                             # noqa: BLE001
        _sched_fail(SCHED_RC["roster"], "E_SCHEDULER_ROSTER_BAD", "编制表 %s 解析失败：%s" % (ROSTER, e))
    keys = {}
    for a in (d.get("ags") or []):
        if not isinstance(a, dict):
            continue
        for k in (a.get("id"), a.get("name"), a.get("seat")):
            if k:
                keys[str(k)] = a
    if not keys:
        _sched_fail(SCHED_RC["roster"], "E_SCHEDULER_ROSTER_EMPTY", "编制表 %s 里没有任何席位条目" % ROSTER)
    return keys


def scheduler_route(cfg_path=None):
    """读登记表 → 本次调度事件的**真实收件人**。任何一格不成立 ⇒ SchedRouteError（fail-closed）。

    返回 {"seat","ag","session_id","delivery","by","cfg","source"}：
      seat       要传给 ag-chat 的 --to（登记表 active_scheduler.seat；只有缺 seat 才退 ag）
      session_id 该收件人经 seat-send --resolve 回路解析到的会话（解析不到 ⇒ rc=73）
      delivery   事件信道（必须显式 direct/defer：缺了不猜默认值，ag-chat 缺它直接 rc=14）
    """
    path = cfg_path or SCHEDULER_CFG
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    except FileNotFoundError:
        _sched_fail(SCHED_RC["cfg"], "E_SCHEDULER_CFG_MISSING",
                    "调度器登记表不存在：%s ⇒ 不知道该把事件投给谁（禁止回落默认席位）" % path)
    except Exception as e:                                             # noqa: BLE001
        _sched_fail(SCHED_RC["cfg"], "E_SCHEDULER_CFG_BAD", "调度器登记表 %s 解析失败：%s" % (path, e))
    act = (cfg.get("active_scheduler") if isinstance(cfg, dict) else None)
    if not isinstance(act, dict) or not (act.get("ag") or act.get("seat")):
        _sched_fail(SCHED_RC["cfg"], "E_SCHEDULER_NO_ACTIVE",
                    "%s 里没有 active_scheduler ⇒ 没指定调度器、事件无处可投（拒绝派单）" % path)
    ag = str(act.get("ag") or "").strip()
    seat = str(act.get("seat") or ag).strip()
    keys = _roster_keys()
    if ag not in keys and seat not in keys:
        _sched_fail(SCHED_RC["roster"], "E_SCHEDULER_NOT_IN_ROSTER",
                    "登记表指定的调度器 %s（ag=%s）不在编制表 %s 内 ⇒ 拒投"
                    "（事件不许发给不在编的席）" % (seat, ag or "-", os.path.basename(ROSTER)))
    got = _seat_send_resolve(seat)
    if not got:
        _sched_fail(SCHED_RC["seat"], "E_SCHEDULER_SEAT_UNRESOLVED",
                    "调度器席位 %r 解析不到会话（seat-send --resolve 失败/有歧义）⇒ 事件投不出去" % seat)
    ec = (cfg.get("event_channel") or {}) if isinstance(cfg, dict) else {}
    delivery = str(ec.get("delivery") or "").strip()
    if delivery not in SCHED_DELIVERIES:
        _sched_fail(SCHED_RC["channel"], "E_SCHEDULER_CHANNEL",
                    "event_channel.delivery=%r 不合法（只认 direct/defer；不猜默认值）" % delivery)
    return {"seat": seat, "ag": ag, "session_id": str(got.get("sid") or ""),
            "delivery": delivery, "by": str(ec.get("sender_by") or "dispatch-poll"),
            "cfg": path, "source": "%s:active_scheduler.seat" % os.path.basename(path)}


def src_fingerprint(no_deliver=False, dry_run=False):
    """★ 2026-12-05 06:2x（第 60 笔）：「谁发的」查到 argv 就断了 —— argv 只说明参数，
    真正决定行为的是**哪一份代码 + 哪本账 + 哪个队列 + 四个开关**。
    TSK-DEL-0441 的重投形状正是「argv 像夹具（--note ft-test），却真投进生产信箱」，
    光看 argv 判不出来。故这五项一起印（正文 + stderr 共用同一份真值）。
    `src=` 已进 SCHED_VOLATILE_RE ⇒ 不影响幂等键与正文指纹。"""
    _f = lambda k: (os.environ.get(k) or "-")
    return "exe=%s BASE=%s ledger=%s queue=%s nd=%s dry=%s fixdl=%s force=%s" % (
        os.path.abspath(__file__), BASE, _ledger_realpath(), os.path.abspath(QUEUE),
        ("1" if (bool(no_deliver) or _f("DISPATCH_SCHED_EVENT_NO_DELIVER") == "1") else "0"),
        ("1" if (bool(dry_run) or _f("DISPATCH_SCHED_EVENT_DRY") == "1") else "0"),
        _f("DISPATCH_SCHED_EVENT_ALLOW_FIXTURE_DELIVER"),
        _f("SCHED_EVENT_FORCE"))


def sched_event_text(task, route, trigger, target_seat=None):
    """调度事件正文。首行带固定标记（判据件靠它从 chats.jsonl 里认事件，不靠猜）。

    ★ 2026-12-01 22:3x（陈正齐第二轮复核 §1.3 抓到的真缺陷）：正文原来**不带被派席位**，
    于是「同一 task 派给两个不同席位」生成的两封事件正文**逐字相同** ⇒ ag-chat 的
    chat 去重把它们判成 duplicate（rc=20）⇒ 第二席派不出去、判 rc=75。
    队列层按席位去重（放行）而事件层按正文去重（拒绝），两层口径不一致 —— 这就是缺陷本体。
    修法：正文带上 `被派席位`，让"同单不同席"是两封不同事件（而不是给去重开例外）。
    """
    head = "%s 任务=%s" % (SCHED_EVENT_MARK, task)
    if target_seat:
        head += "｜席位=%s" % target_seat
    return "\n".join([
        head,
        "",
        "要调度：%s（触发源：%s）" % (task, trigger),
        "调度器：%s（ag=%s｜sid=%s）" % (route["seat"], route["ag"] or "-", route["session_id"] or "-"),
        "收件人来源：%s —— **从登记表读，不是硬编码**" % route["source"],
        # ★ 事件必须自带来源指纹：重复投递那件事查了半天，卡在"谁发的"查不出来
        #   （服务日志里没有、台账里也没有）⇒ 让每条事件的正文自己带上 pid 与 argv。
        #   不进指纹（见 SCHED_VOLATILE_RE 的 pid/argv 两条），只给人看。
        "来源：pid=%s argv=%s" % (os.getpid(), " ".join(sys.argv[1:])[:120]),
        # ★ 2026-12-05 06:2x（第 60 笔 · 查凶手差一格）：上面那行只说明"哪个进程、什么参数"，
        #   没说**是哪一份代码、哪本账、哪个队列、哪些环境开关**。而 TSK-DEL-0441 的重投
        #   （每 ~30min 一封、argv 带 `--note ft-test`）恰好是"参数看着像夹具、却真投进生产信箱"，
        #   这种形状光靠 argv 判不出来 —— 必须把 exe/账/队列/开关一起印进正文。
        #   为什么不进指纹：全部是易变或环境相关片段，已由 SCHED_VOLATILE_RE 的 src= 一条归一。
        "来源2：src=%s" % src_fingerprint(),
        "信道：ag-chat / delivery=%s（本事件要求把这张单推起来，不需要回执）" % route["delivery"],
        "",
        "① 读台账真值：grep -n '%s' data/task-registry.jsonl" % task,
        "② 起 run：python3 tools/run-layer.py start --ag <执行席> --task %s --text '<补派说明>'" % task,
        "③ 跟到终态 + run_reap（僵尸=0）",
        "④ 只负责把单推起来：不改单口径、不自签验收（第二席核验，§15）",
        "",
        "—— tools/dispatch-poll.py 生成；换调度器 = config/dispatch/scheduler.json（scheduler-designate --set）",
    ])


def _resolve_scheduler_for_display(route=None):
    """只解析收件人用于观测（夹具不投递时也要能说出"本该投给谁"）。失败返回 (None, None, None)。"""
    try:
        cfg = _load_scheduler_cfg()
        seat = (cfg.get("active_scheduler") or cfg.get("scheduler") or {}).get("seat") \
            if isinstance(cfg.get("active_scheduler") or cfg.get("scheduler"), dict) else \
            (cfg.get("active_scheduler") or cfg.get("scheduler"))
        if not seat:
            return None, None, None
        ag = (ROSTER.get(seat) or {}).get("ag_id") or AGNAME_TO_ID.get(seat)
        sid = (ROSTER.get(seat) or {}).get("session_id")
        return seat, ag, sid
    except Exception:
        return None, None, None


# ★ 2026-12-04 19:1x（自查抓到**自己家的洞**）：`--once（周期触发 cycle-498994）` 把
#   **轮次号**写进 trigger，而轮次号每轮都变 ⇒ 键每轮不同、正文指纹每轮不同 ⇒
#   周期腿的幂等**从来没生效过**（原 8 格判据全用常量 trigger，测不出这个形状）。
#   同理 scheduler-designate 的正文里带 `生成于 <ISO 时间>`。
#   CTO 判据①原话：键不许含 ts/轮次/pid ⇒ 这些易变片段必须在算键/算指纹**之前**归一掉。
# ★ 2026-12-05 02:3x：正文里新增「来源：pid=… argv=…」用于**定位是谁发的**（重复投递查不出凶手）。
#   但它是易变片段（每次 pid 不同）⇒ 必须同时进 volatile 正则，否则正文一增就破坏幂等。
SCHED_VOLATILE_RE = re.compile(r"(cycle-\d+|生成于\s*[0-9][0-9T:.+\-]*\d|pid=\d+|argv=[^\n]*|src=[^\n]*)", re.I)


def sched_canon(s):
    """把易变片段替成常量，使「同一逻辑事件」在任何一轮得到同一个键与指纹。"""
    return SCHED_VOLATILE_RE.sub("<volatile>", s or "")


def sched_event_key(task, seat, trigger, target_seat=None):
    """★ 2026-12-04 18:1x（CTO chat-20261204-180119-257d97 实测：同一封调度事件投了 3~4 次）：
    **投递幂等键** = (task, 收件席位, 触发源, 被派席位)。

    为什么不是「每轮加时间戳/轮次」：那是**脱敏式修法** —— 每轮都生成新键 ⇒ 永远不命中 ⇒
    去重形同虚设（CTO 明令禁止）。这个键只描述**事件身份**，不描述「什么时候发的」。

    为什么不能只用 (task, seat)：同一封单在**同一席位**上重新派（上一轮 run 失败、队列里
    出现新的 enqueue 事件）是**合法的新事件**，键里必须能区分。故键里带触发源 —— 而
    `dispatch-poll --enqueue` 这条路径的触发源是常量，所以**重派要显式放行**
    （`SCHED_EVENT_FORCE=1`）：默认"投过就不再投"，重投必须是人的决定，不是循环的副作用。
    """
    trigger = sched_canon(trigger)   # 轮次/时间不进键（CTO 判据①）
    return "|".join([str(task or ""), str(seat or ""), str(trigger or ""), str(target_seat or "")])


def sched_ledger_hit(key, path=None, body_sha=None):
    """已投递集合（append-only 落盘）里查这个键。返回命中的那行（dict）或 None。

    ★ 2026-12-04 19:4x（第二席陈方思破坏性验证 chat-20261204-193330 抓到的**真缺陷**，我修）：
      原实现 `for ln: if r["key"]==key: return r` 返回**第一条**命中就 return。
      台账 append-only ⇒ 同键正文合法变过一次后就有 2 行（旧 sha、新 sha）；下一轮返回**旧 sha**
      ⇒ 与当前 sha 不等 ⇒ 判「正文又变了」⇒ **该事件此后永久免去重**（键没变、比较基准取旧值，
      这是"脱敏式修法"换了个入口回来）。
      修法（陈方思给的 (b)，语义最准）：判重按 **(key, body_sha16) 二元组** ——
      「这个事件 + 这份正文已经投过」就跳过；没投过这份正文就放行。
      ⇒ 正文 A→B 后再发 B 会跳过；改回 A 也会跳过（A 也投过了）。
      另：不给 body_sha 时返回**最后一条**（append-only 末行即最新），不再返回第一条。

    为什么不复用 chats.jsonl 当集合：chats.jsonl 每封写 2 行（intent + chat），
    且**同文本跨会话会有多条**（收件人不同）——在它上面判幂等要靠哈希猜语义。
    这里是**去重专用的最小台账**：一行一次真投递，字段只留定键要素 + chat_id 便于追。
    """
    p = path or SCHED_EVENT_LEDGER
    hit = None
    try:
        with open(p, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if r.get("key") != key:
                    continue
                if body_sha is not None and r.get("body_sha16") != body_sha:
                    continue
                hit = r                      # 不 break：append-only ⇒ 末行才是最新
    except FileNotFoundError:
        return None
    except OSError:
        return None
    return hit
    return None


def sched_body_sha16(text):
    """正文**语义指纹**：sha256(正文)[:16]。

    ★ 2026-12-04 18:4x（CTO chat-20261204-183440-5dc9fb 判据②「内容真变了 ⇒ 允许再投」）：
    只有 (task,seat,trigger) 三元键时，「有人补一行说明」会被当成重复永久挡住 ——
    幂等被做成了静音。故落盘时记正文指纹，命中时**比对正文**：
      同键 + 同指纹 ⇒ 真重复，跳过；同键 + 指纹变了 ⇒ 内容真变，放行（追加新记录）。
    ★ 但现实里两个生产者都会塞易变片段（dispatch-poll 的 `cycle-N`、designate 的 `生成于 <ts>`），
    所以指纹算在 **sched_canon()** 归一后的正文上；正文本身**不**改写（台账里留原样，便于人读）；

    这一点必须守住，否则又退化成「每轮新键 = 去重形同虚设」（CTO 明令禁止的脱敏式修法）。
    """
    return hashlib.sha256(sched_canon(text).encode("utf-8")).hexdigest()[:16]


def _dedupe_log(what, key, code=None, chat_id=None, body_sha=None, extra="", path=None):
    """幂等决策留痕（append-only）。**为什么需要**：生产里没有 journal，
    判决分支（跳过/放行/记账）原来只打到 stdout ⇒ 没人看得见，只能事后拿尺子猜。
    2026-12-04 20:1x（CTO：修完没跑生产尺子）之后加的。"""
    p = path or os.environ.get("SCHED_EVENT_DEDUPE_LOG") or os.path.join(
        BASE, "reports", "sched-event-dedupe.log")
    rec = "%s\t%s\tkey=%s\trc=%s\tchat=%s\tsha=%s\t%s" % (
        now(), what, key, code if code is not None else "-", chat_id or "-",
        body_sha or "-", extra)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(rec + "\n")
    except OSError:
        pass
    return rec


def _pseudo_ids(path=None):
    """调度事件的伪 id 白名单（周期节拍自带事件，不是任务台账里的单）。"""
    p = path or os.environ.get("SCHED_EVENT_PSEUDO_IDS") or os.path.join(
        BASE, "config", "dispatch", "sched-event-pseudo-ids.json")
    try:
        with open(p, encoding="utf-8") as f:
            return set((json.load(f) or {}).get("ids") or {})
    except (OSError, ValueError):
        return set()


def _ledger_realpath(path=None):
    """台账**真实**绝对路径（realpath 解软链）。★ 陈小九 213122 要求：
    "台账里有几行" 与 "程序写的是哪本台账" 不是一个问题 —— 所以每次投递/记账都要把这行打出来。"""
    p = path or SCHED_EVENT_LEDGER
    try:
        return os.path.realpath(os.path.abspath(p))
    except OSError:
        return p


def sched_ledger_add(key, task, seat, trigger, target_seat, chat_id=None, rc=None, body=None,
                     path=None, note=None):
    """记一次真投递。append-only（不原地改），写失败只告警不阻断投递。

    ★ 2026-12-05 01:0x（陈方思 chat-20261205-0030 §三/§四）：`note` 是给**投达决定本身**留的标记，
      例如 `in_allowlist_but_selfreport_false`。为什么必须进台账行：原来的冲突留痕只有一行 stderr，
      而 stderr 进 journal、会轮转、会被 `> /dev/null` 丢掉 —— 那是"最不持久的一种备查"。
      顺序纪律：**先把留痕落到持久件（台账行），再关易失的那一路（stderr）**；反过来做等于把留痕整个抹掉。"""
    p = path or SCHED_EVENT_LEDGER
    rec = {"key": key, "task": task, "seat": seat, "trigger": trigger,
           "target_seat": target_seat, "chat_id": chat_id, "rc": rc,
           "body_sha16": sched_body_sha16(body) if body is not None else None, "ts": now()}
    if note:
        rec["note"] = note
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as e:
        print("[sched-event] WARN 已投递台账写不进去（%s）：本轮不阻断投递，但幂等会丢" % e,
              file=sys.stderr)
    return rec


def emit_scheduler_event(task, trigger="dispatch-poll", dry_run=False, no_deliver=False, route=None,
                         target_seat=None):
    """把一条调度事件投给登记表里的 active_scheduler，返回 ag-chat 协议码（0=已回 / 2=已受理）。

    fail-closed：路由不成立 ⇒ SchedRouteError（rc=71..74）；发送失败 ⇒ rc=75。
    测试注入缝（与本文件其它段一致）：DISPATCH_SCHED_EVENT_DRY=1 / DISPATCH_SCHED_EVENT_NO_DELIVER=1。
    """
    route = route or scheduler_route()
    # ★ 2026-12-05 06:2x（第 60 笔）：事件正文自带"**这一份代码**在什么环境下发的"指纹。
    #   查 TSK-DEL-0441 重投时，argv 只告诉我"参数像夹具"（--note ft-test），
    #   但真正决定行为的是 exe 路径 / BASE / 台账 / 队列 / 四个开关 —— argv 里一个都看不到。
    #   ⇒ 把它们印进正文（src= 已进 volatile 正则，不影响幂等键与指纹）。
    print("[sched-event][src] %s" % src_fingerprint(no_deliver, dry_run), file=sys.stderr)
    # ★ 2026-12-02 00:1x：幽灵单不许真投。实测 22:08–23:47 调度器收到 47 封 `[调度事件]`
    #   对应的 TSK-CRIT34-* 在台账里**根本不存在**（判据件的夹具 id 漏进生产投递）——
    #   调度器被叫醒去调度一张不存在的单，纯烧 token，且把"事件"和"真任务"混为一谈。
    #   口径：入队本身仍放行（夹具需要，TSK-DEL-0570③ 已有据），但**真投递**要求台账里有这张单；
    #   夹具走 DISPATCH_SCHED_EVENT_NO_DELIVER=1 或显式 DISPATCH_SCHED_EVENT_ALLOW_PHANTOM=1。
    text = sched_event_text(task, route, trigger, target_seat=target_seat)
    argv = [sys.executable, AGCHAT, "send", "--to", route["seat"],
            "--delivery", route["delivery"], "--by", route["by"],
            "--task", str(task), "--text", text]
    nd = bool(no_deliver) or os.environ.get("DISPATCH_SCHED_EVENT_NO_DELIVER") == "1"
    if nd:
        argv.append("--no-deliver")
    if dry_run or os.environ.get("DISPATCH_SCHED_EVENT_DRY") == "1":
        print("[sched-event] dry-run：to=%s（%s）delivery=%s\n  argv=%s"
              % (route["seat"], route["source"], route["delivery"], json.dumps(argv, ensure_ascii=False)))
        return 0
    # ★ 自我寻址不是失败（2026-12-01 21:47 实测：调度器本人 `--enqueue` ⇒ ag-chat rc=10
    #   state=self_addressed ⇒ 派单被判 rc=75「不完成」，④「第一次入队 rc=0」当场假红）。
    #   调度器 = 发件人时，"把事件投给调度器"退化为"我自己就知道这张单"，是 no-op 不是错误。
    #   记 state=self_addressed 且 rc=0、不投递。**dry-run / --no-deliver 不走这条捷径**：
    #   那两个口的语义是"把将要投的东西打出来/走一遍壳"，判据件靠它们核真实收件人（A15）。
    _me_sid = (os.environ.get("DSH_SESSION_ID") or "").strip()
    _me_ag = (os.environ.get("DSH_AG_ID") or os.environ.get("AG_ID") or "").strip()
    _same_sid = bool(_me_sid) and _me_sid == (route.get("session_id") or "")
    _same_ag = bool(_me_ag) and _me_ag == (route.get("ag") or "")
    if (not nd) and (_same_sid or _same_ag):
        print("[sched-event] %s → %s（ag=%s｜delivery=%s｜chat=-｜state=self_addressed｜rc=0）"
              % (task, route["seat"], route.get("ag") or "-", route.get("delivery") or "-"),
              file=sys.stderr)
        print("[sched-event] 调度器即本会话（sid 相同=%s｜ag 相同=%s）⇒ 自我寻址按 no-op 处理："
              "不算发送失败、不投递" % (_same_sid, _same_ag), file=sys.stderr)
        return 0
    # ★ 2026-12-02 00:4x（陈方端核验抓到的回归）：幽灵单拦截一度放在 self_addressed **之前**，
    #   于是 `_test-criteria-08.py` 的 A16（调度器=发件人）被 E_TASK_PHANTOM 判 rc=75，15/16 崩。
    #   语义上自我寻址根本不投递，也不该被"台账里有没有这张单"挡；故置于其后。
    # ★ 2026-12-02 01:0x（回执里 17 封 `[调度事件]` 全是 TSK-CRIT34-* 幽灵单，且 00:18–00:26 仍在进）：
    #   根因不是"没查台账"，而是**查的是夹具台账**——判据件用 TASK_REGISTRY=/tmp/… 跑，
    #   那些 id 在夹具台账里真存在 ⇒ 幽灵单检查放行 ⇒ 事件投进了**生产调度器**（我的收件箱）。
    #   口径：台账一旦不是生产台账，这轮就是夹具，**不许**向生产调度器投递（除非显式放行）。
    _prod_registry = os.path.join(BASE, "data/task-registry.jsonl")
    _is_fixture_ledger = os.path.abspath(REGISTRY) != os.path.abspath(_prod_registry)
    # ★ 2026-12-04 18:2x（CTO 实测：TSK-DEL-0441 / TSK-FT-SCHED 同一封投了 3~4 次）：
    #   只隔离**队列**、台账仍是生产件的判据运行，原来照样真投给生产调度器 ——
    #   上面这道夹具拦截只看了 REGISTRY。实测证据：4 封事件的触发源都是
    #   `dispatch-poll --enqueue`，而生产 queue.jsonl 里 TSK-DEL-0441 只有 2026-11-29 那一条
    #   （TSK-FT-SCHED 一条都没有）⇒ 那几次的 enqueue 行写到了别处（夹具队列），事件却投进了生产。
    #   ⇒ 队列不是生产队列 = 夹具运行，与台账同口径处理。
    _prod_queue = os.path.join(BASE, "data/dispatch/queue.jsonl")
    _is_fixture_queue = os.path.abspath(QUEUE) != os.path.abspath(_prod_queue)
    if ((_is_fixture_ledger or _is_fixture_queue)
            and not nd                      # ★ 用 nd（含 env），不是参数：A15 是用 env 设的
            and not (dry_run or os.environ.get("DISPATCH_SCHED_EVENT_DRY") == "1")
            and os.environ.get("DISPATCH_SCHED_EVENT_ALLOW_FIXTURE_DELIVER") != "1"):
        # 仍要把**解析出来的收件人**打出来：A15 的判据是"调度事件收件人 == 登记表席位"，
        # 那是路由正确性，不该因为"不投递"而失去观测（否则以夹具跑就永远看不到收件人）。
        _fix_seat, _fix_ag, _fix_sid = _resolve_scheduler_for_display(route)
        print("[sched-event] %s → %s（ag=%s｜delivery=fixture-no-deliver｜state=fixture_no_deliver｜rc=0）"
              % (task, _fix_seat or "(登记表无调度器)", _fix_ag or "-"), file=sys.stderr)
        print("[sched-event] %s：%s 在夹具路径（台账=%s｜队列=%s）⇒ 这是夹具运行，**不向生产调度器投递**。"
              "\n  要真投请显式设 DISPATCH_SCHED_EVENT_ALLOW_FIXTURE_DELIVER=1；"
              "只测不投请设 DISPATCH_SCHED_EVENT_NO_DELIVER=1。"
              % (task, "台账与队列都" if (_is_fixture_ledger and _is_fixture_queue)
                 else ("台账" if _is_fixture_ledger else "队列"), REGISTRY, QUEUE), file=sys.stderr)
        return 0
    # ★ 2026-12-04 21:0x（CTO chat-20261204-210324：台账 0 行 = 幂等结构上不可能生效）：
    #   实测 20:10/20:27/20:59 三轮"投递"全是**影子行** —— 进程环境里带着
    #   DISPATCH_SCHED_EVENT_NO_DELIVER=1 ⇒ ag-chat 收 --no-deliver ⇒ 不投对方信箱、也不记账
    #   ⇒ 每轮都"发"一次、每次都等于没发。影子模式是**判据件**的开关，用在生产件上就是静默空转。
    #   口径：生产台账 + 生产队列 + 影子 ⇒ fail-closed（rc=75），并落留痕；逃生阀
    #   DISPATCH_SCHED_EVENT_ALLOW_SHADOW=1 显式声明"我知道这是影子"。
    if (bool(no_deliver) or os.environ.get("DISPATCH_SCHED_EVENT_NO_DELIVER") == "1") and not dry_run \
            and not (_is_fixture_ledger or _is_fixture_queue) \
            and os.environ.get("DISPATCH_SCHED_EVENT_ALLOW_SHADOW") != "1":
        _k = sched_event_key(task, route.get("seat"), trigger, target_seat)
        _dedupe_log("影子发送·拒绝", _k, None, None, sched_body_sha16(text),
                    extra="生产台账+生产队列却带 --no-deliver：不投不记账 ⇒ 等于没发")
        _sched_fail(SCHED_RC["send"], "E_SHADOW_IN_PRODUCTION",
                    "生产台账/队列 + --no-deliver（或环境 DISPATCH_SCHED_EVENT_NO_DELIVER=1）"
                    "⇒ 这一轮**什么都没投、也不会记账**，下一轮还会照发。"
                    "影子模式只给判据件用；确认要影子请显式设 DISPATCH_SCHED_EVENT_ALLOW_SHADOW=1")
    _nd_pre = bool(no_deliver) or os.environ.get("DISPATCH_SCHED_EVENT_NO_DELIVER") == "1"
    _dry_pre = bool(dry_run) or os.environ.get("DISPATCH_SCHED_EVENT_DRY") == "1"
    # ★ 2026-12-04 18:2x（CTO 判据①：同 (task,seat,trigger) 连投两轮 ⇒ 只增 1 行）：
    #   投递前先查「已投递集合」。命中就跳过并明说，**不静默**（静默跳过与"没生成事件"同形）。
    #   放在 dry-run / no-deliver 之后：那两个口的语义是"把将要投的打印出来"，不该被幂等挡住。
    _ev_key = sched_event_key(task, route.get("seat"), trigger, target_seat)
    _new_sha = sched_body_sha16(text)      # 记账/留痕要用；SCHED_EVENT_FORCE=1 时也必须已定义
    # ★ 2026-12-05 02:3x（第 48 笔错账的收口）：dedupe 台账里「按名单记投达」60+ 条，
    #   而 sched-event-delivered.jsonl 只有 5 行 ⇒ 记账分支要么没走到、要么写到了别的台账。
    #   光看两个文件对不上时**猜不出**是哪一种，所以每次投递都打一行可核对的真值：
    #   pid / argv / 三本路径（台账、队列、登记表）。下一轮直接拿这行去对文件，不再靠推理。
    print("[sched-event][probe] pid=%s argv=%s" % (os.getpid(),
          " ".join(sys.argv[1:])[:160]), file=sys.stderr)
    print("[sched-event][probe] LEDGER=%s QUEUE=%s REGISTRY=%s" % (
          _ledger_realpath(), os.path.realpath(os.path.abspath(QUEUE)),
          os.path.realpath(os.path.abspath(REGISTRY))), file=sys.stderr)
    # ★ 2026-12-04 21:3x（CTO 213122 ②③）：判重/记账**各自**打真值，别让人靠猜。
    #   LEDGER 用 realpath：环境变量（SCHED_EVENT_LEDGER / TASK_REGISTER_ROOT / BASE）任一处不同，
    #   写的就不是别人读的那本 —— 而"两边都看起来正常"正是这类事故的伪装。
    print("[sched-event][diag] LEDGER=%s" % _ledger_realpath(), file=sys.stderr)
    print("[sched-event][diag] KEY=%s SHA=%s" % (_ev_key, _new_sha), file=sys.stderr)
    # （账投分裂守卫放在判重段内：key/sha 已就绪，且与被判的那一处相邻）
    # ★ 2026-12-05 03:0x（机制级，第 50 笔：这是"每 33 分钟重投一次"的真根因）
    #   现象：dedupe 决策日志里 0441 / TSK-FT-SCHED 「按名单记投达」一次次出现，
    #        而生产台账 sched-event-delivered.jsonl 只有 5 行 —— 记账写进了**夹具台账**。
    #   机理：SCHED_EVENT_LEDGER 可被环境变量改（夹具必须能改，否则夹具会污染生产台账）。
    #        于是「记账在哪本账上」与「投递给谁」**解耦**了：
    #          · 夹具台账 + 生产队列/台账 + DISPATCH_SCHED_EVENT_ALLOW_FIXTURE_DELIVER=1
    #          ⇒ 真投给了生产调度器，却记在 /tmp 的账上
    #          ⇒ 下一轮（无论夹具还是生产）都查不到"投过" ⇒ 再投一次 ⇒ 无限重投。
    #   口径：**账投同源**。脱离生产台账就不许投给生产收件人；且这道拦截**不给放行开关**——
    #        ALLOW_FIXTURE_DELIVER 是给"夹具队列/夹具台账"用的，不能变成"用夹具账投生产"的后门。
    #        要测真投，就用真台账（真投本来就会真记，这是对的）。
    _prod_sched_ledger = os.path.join(BASE, "data/dispatch/sched-event-delivered.jsonl")
    _is_fixture_sched_ledger = os.path.abspath(_ledger_realpath()) != os.path.abspath(_prod_sched_ledger)
    # ★ 只拦"真投给生产收件人"：判据件常把台账/队列/登记表/agchat 全钉在夹具上，那种投递
    #   根本到不了真实信箱，不该被拦（否则 33 格幂等判据件会整片转红 —— 我第一版就是这样，
    #   实测 24 格全红）。所以这道守卫的适用面是：
    #     台账不是生产台账 **且** 用的还是生产 ag-chat **且** 收件人来自生产调度器登记表。
    _prod_agchat = os.path.join(BASE, "tools/ag-chat.py")
    _prod_sched_cfg = os.path.join(BASE, "config/dispatch/scheduler.json")
    _delivers_to_prod = (os.path.realpath(AGCHAT) == os.path.realpath(_prod_agchat)
                         and os.path.realpath(SCHEDULER_CFG) == os.path.realpath(_prod_sched_cfg))
    if (_is_fixture_sched_ledger and _delivers_to_prod
            and not nd
            and not (dry_run or os.environ.get("DISPATCH_SCHED_EVENT_DRY") == "1")):
        _fix2_seat, _fix2_ag, _ = _resolve_scheduler_for_display(route)
        print("[sched-event] %s → %s（ag=%s｜delivery=split-guard-no-deliver｜state=ledger_split｜rc=0）"
              % (task, _fix2_seat or "(登记表无调度器)", _fix2_ag or "-"), file=sys.stderr)
        print("[sched-event] %s：重投台账在夹具路径（%s）≠ 生产台账（%s）⇒ **不投**。"
              "\n  理由：记在夹具账上的「投过了」，下一轮查不到 ⇒ 同一事件会被无限重投"
              "（实测 33 分钟一封）。账投必须同源；这道拦截**没有放行开关**，"
              "要测真投就用真台账。" % (task, _ledger_realpath(), _prod_sched_ledger), file=sys.stderr)
        # ★ 就地算 key/sha：守卫位置在 _ev_key 赋值**之前**（那两行由判重段定义），
        #   直接引用会 UnboundLocalError —— 实测踩到。这里不依赖后文变量。
        _dedupe_log("账投分裂·拒绝",
                    sched_event_key(task, route.get("seat"), trigger, target_seat),
                    None, None, sched_body_sha16(text),
                    extra="台账=%s ≠ 生产台账 ⇒ 不投（防无限重投）" % _ledger_realpath())
        return 0
    if not _nd_pre and not _dry_pre and os.environ.get("SCHED_EVENT_FORCE") != "1":
        # 判重按 **(key, 正文指纹) 二元组**：这份正文投过才算投过（陈方思 chat-193330 的修法 b）。
        _hit_same = sched_ledger_hit(_ev_key, body_sha=_new_sha)
        if _hit_same:
            _why_p = ("正文指纹相同" if _hit_same.get("body_sha16")
                      else "旧记录无正文指纹（保守按重复处理）")
            print("⏭ 已投递，跳过：%s（key=%s｜首次 %s｜chat=%s｜rc=%s｜%s）"
                  % (task, _ev_key, _hit_same.get("ts") or "-", _hit_same.get("chat_id") or "-",
                     _hit_same.get("rc"), _why_p))
            _dedupe_log("跳过已投过", _ev_key, None, _hit_same.get("chat_id"), _new_sha,
                        extra="首次 %s" % (_hit_same.get("ts") or "-"))
            print("[sched-event][diag] HIT=yes（首次 %s｜该行 sha=%s｜chat=%s）"
                  % (_hit_same.get("ts") or "-", _hit_same.get("body_sha16") or "-",
                     _hit_same.get("chat_id") or "-"), file=sys.stderr)
            print("[sched-event] 该事件**这份正文**已投过 ⇒ 本轮不重投（判重=(key,正文指纹)；"
                  "正文变了自动放行）。确需强制重投请显式 SCHED_EVENT_FORCE=1。", file=sys.stderr)
            return 0
        # 同键但**别的**正文投过 ⇒ 明说内容变了，放行（这是真事件，不是重复）
        _hit_any = sched_ledger_hit(_ev_key)
        print("[sched-event][diag] HIT=%s" % ("yes-but-body-differs" if _hit_any else "no"),
              file=sys.stderr)
        if _hit_any:
            print("[sched-event] 同一事件的**正文变了**（%s → %s）⇒ 允许重投（内容变化才是真事件）"
                  % (_hit_any.get("body_sha16"), _new_sha), file=sys.stderr)
    # ★ 2026-12-05 02:2x（本席自查）：原来幽灵单检查与"记账"共用同一个门 `not _nd_pre and not _dry_pre`，
    #   于是**任何带 --no-deliver/dry 的路径既不查幽灵、也不记账**；而这类路径在判据件里遍地都是。
    #   口径改为：幽灵检查**无条件做**（dry/no-deliver 下也做，只是打印"本会拒绝"而不抛）；
    #   记账仍绑投达（这是对的）。
    if os.environ.get("DISPATCH_SCHED_EVENT_ALLOW_PHANTOM") != "1":
        _rst, _ = registry_task_status(task)
        if _rst is None and task in _pseudo_ids():
            # ★ 2026-12-04 21:35：周期节拍自带的事件（STEP0-HEARTBEAT）不建假单，走**有据可查**的白名单。
            #   不拆幽灵单守卫（它挡的是"夹具 id 漏进生产投递"那次事故），只给节拍开一条明账。
            print("[sched-event] %s 属伪 id 白名单（config/dispatch/sched-event-pseudo-ids.json）"
                  "⇒ 免幽灵单检查，仍走去重/记账" % task, file=sys.stderr)
        elif _rst is None and (_nd_pre or _dry_pre):
            print("[sched-event] %s 是幽灵单（台账无此 id），本轮因 dry/no-deliver 未抛错；"
                  "真投时会被 E_TASK_PHANTOM 拦下" % task, file=sys.stderr)
        elif _rst is None:
            _sched_fail(SCHED_RC["send"], "E_TASK_PHANTOM",
                        "台账里没有 %s：拒绝把「不存在的单」投给调度器（夹具请设 "
                        "DISPATCH_SCHED_EVENT_NO_DELIVER=1 或 DISPATCH_SCHED_EVENT_ALLOW_PHANTOM=1）" % task)
    if not os.path.exists(AGCHAT):
        _sched_fail(SCHED_RC["send"], "E_SCHEDULER_NO_AGCHAT",
                    "找不到 %s：调度事件发不出去（派单不许静默继续）" % AGCHAT)
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        _sched_fail(SCHED_RC["send"], "E_SCHEDULER_SEND_TIMEOUT", "ag-chat 超时：调度事件未确认发出")
    info = {}
    for ln in reversed((r.stdout or "").strip().splitlines()):
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                info = json.loads(ln)
                break
            except ValueError:
                continue
    code = info.get("code", r.returncode)
    print("[sched-event] %s → %s（ag=%s｜delivery=%s｜chat=%s｜state=%s｜rc=%s）"
          % (task, route["seat"], route["ag"] or "-", route["delivery"],
             info.get("chat_id") or "-", info.get("state") or info.get("error") or "-", code))
    # ★ 2026-12-01 22:4x（VP 22:39 回执 + 我 22:19 实测）：`duplicate_chat`(rc=20) 的语义是
    #   「**已经投过了**」，不是「投递失败」。原来把它当失败 ⇒ E_SCHEDULER_SEND_FAILED rc=75
    #   ⇒ 同一 (to, text) 在去重窗口内重跑一次，整条 enqueue 就判红（判据④于是**时红时绿**，
    #   取决于"上次跑过没有"——判据居然有状态，这是最坏的一种不可复算）。
    #   判法：rc=20 = 幂等命中 = 该事件此前已投达同一收件人 ⇒ 视为 no-op 成功（rc 记 0）。
    # ★ 2026-12-04 20:1x（CTO 20:03 实测：生产仍 8.33 倍 ⇒ 我 15 格没覆盖生产形状，他点的是"没跑生产尺子"）：
    #   病根在**记账口径**，不在键：原来只把 code in (0,2,20) 记为"投达成"，
    #   而生产里调度器常年 rc=3（`acked_other`：信箱收到了、确认态是别的）⇒ 每轮都判"没投成"
    #   ⇒ 不落台账 ⇒ 下一轮再投 ⇒ 每 15 分钟一封，233 行/6 个对象。
    #   口径（CTO 判据②的字面意思）：**投达 = ag-chat 落了 chat 行**（info 里有 chat_id），
    #   或 code=20（duplicate ⇒ 此前已投达同一收件人）。`未投达`= rc=4 起不来 / rc=10 发给自己。
    #   rc=3 里混着两种（acked_other=已投达 / E_DIGEST_QUEUE_UNWRITABLE=没落盘），
    #   所以判据不能只看 rc 数字，要看**有没有 chat_id** —— 这正是"证据优先于码表"。
    # ★ 2026-12-04 21:0x（陈方思 chat-20261204-203205 ④/④b，我复现并按她的夹具转红）：
    #   ag-chat 码表把**语义相反**的两个 state 折叠在同一个码上：
    #       rc=3 = acked_other（信箱收到了）**也是** not_acked（没接单/被占/投递丢了）
    #   只看码 + 有 chat_id（chat_id 在判定之前就生成了）⇒ not_acked 也被记成"投达"
    #   ⇒ 该事件此后永久跳过、不再重试。所以判据必须吃 **state**，而且要保守：
    #   代价不对称 —— 错记成投达 = 永久丢事件；错记成未投达 = 多投一次（幂等键还在，正文不变能被识别）。
    #   state 缺失 ⇒ 按**未投达**处理。
    # ★ 2026-12-04 22:0x（陈方思 chat 合并回执）：把**排除名单**改成**准入名单**。
    #   理由就是我自己写进注释的那句话落到"默认值"上：排除名单的默认值是**投达**，
    #   而"投达"的代价是**永久丢事件**；准入名单的默认值是**未投达**，代价只是多投一次
    #   （幂等键挡着，正文不变能被识别）。漏掉的不是哪个状态，是**默认值的方向**。
    #   ag-chat 将来新增任何 state（acked_other2 / queued / …）或出现 stubbed（桩投递）⇒ 一律按未投达。
    _DELIVERED_STATES = ("replied", "acked_running", "acked_no_reply", "acked_other", "deferred", "sent")
    _state = str(info.get("state") or "").strip()
    # ★ 2026-12-04 22:5x（陈方思 §三 建议 + CTO 210324 ③）：**两者取并**，不是"delivered 优先"。
    #   原因很硬：ag-chat 的 defer 路径自带 `"delivered": False`（ag-chat.py:1270），
    #   而 CTO 定的是「defer 只要拿到 chat_id 就记已投递」——若改成 delivered 优先，
    #   defer 全部回落成"未投达" ⇒ 每轮重投 ⇒ 正是当初 8.33 倍那个洞（defer 生产里有 800 行）。
    #   所以：`state 在准入名单` **或** `delivered is True` 都算投达；两者都不满足才重投。
    #   好处（她要的那条）：ag-chat 将来新增状态只要自己标 delivered=True，判据自动跟上；
    #   坏处兜住：deferred 仍按 CTO 口径算投达；stubbed/no_deliver/delivered=False ⇒ 仍重投。
    _delivered_flag = info.get("delivered")
    # ★ 冲突优先级（2026-12-04 23:3x）：**已知坏状态压过自报 delivered=True**。
    #   理由：stubbed/not_acked/no_deliver/cannot_start 是"确定没投到"，若因为某个新字段自称投达就记账，
    #   等于让"不会说话的字段"覆盖"明确说了没投达的状态" ⇒ 宁重投不丢（不对称代价）。
    #   未知状态（名单外且不在坏名单）才允许 delivered=True 放行 —— 那是陈方思要的"未来新状态自动跟上"。
    _BAD_STATES = ("not_acked", "no_deliver", "cannot_start", "stubbed")
    _delivered = (bool(info.get("chat_id"))
                  and _state not in _BAD_STATES
                  and (_state in _DELIVERED_STATES or _delivered_flag is True)
                  and code not in (4, 10))
    # ★ 2026-12-05 00:0x（陈方思 chat-20261204-233037 §三）：**反向冲突也要留痕**。
    #   state 在准入名单内、却自报 delivered=False（典型=defer，ag-chat.py:1270）——按名单仍记投达（CTO 210324 ③），
    #   但"名单与自报不一致"本身是信息：将来某路径若"名字还在名单里、实际已不投"，没有这行留痕就没人看得见。
    #   取舍：**一律写 dedupe 台账**（可追溯）；stderr 只对非 deferred 打（defer 是已知良性，800 行会刷成噪声）。
    _selfreport_conflict = (_delivered_flag is False and _state in _DELIVERED_STATES)
    if _selfreport_conflict:
        _dedupe_log("名单与自报不符", _ev_key, code=code, chat_id=info.get("chat_id"), body_sha=_new_sha,
                    extra="state=%s delivered=False ⇒ 按名单记投达（若该路径语义已变请复核）" % _state)
        if _state != "deferred":
            print("[sched-event] ⚠️ state=%s 在准入名单内但自报 delivered=False ⇒ 按名单记投达（留痕备查）"
                  % _state, file=sys.stderr)
    if _delivered_flag is True and _state in ("not_acked", "no_deliver", "cannot_start", "stubbed"):
        print("[sched-event] ⚠️ 投达自报冲突：state=%s 但 delivered=True ⇒ 按 state 判未投达（宁重投不丢）"
              % _state, file=sys.stderr)
        _dedupe_log("投达自报冲突", _ev_key, code=code, chat_id=info.get("chat_id"),
                    body_sha=_new_sha, extra="state=%s delivered=True" % _state)
    ok = (_delivered or code in (0, 2, 20) or str(code) == "None"
          or (nd and str(code).lstrip("-").isdigit()))
    if code == 20:
        print("[sched-event] 幂等命中：该事件此前已投达同一收件人（ag-chat rc=20 duplicate_chat）"
              "⇒ 按 no-op 成功计，不重投也不判失败")
    if not ok:
        _sched_fail(SCHED_RC["send"], "E_SCHEDULER_SEND_FAILED",
                    "调度事件发送失败（ag-chat rc=%s state=%s）⇒ 派单不静默继续"
                    % (code, info.get("state") or info.get("error") or "-"), chat=info.get("chat_id"))
    # ★ 2026-12-04 18:2x：真投达成（含 ag-chat 幂等命中 rc=20）才记进「已投递集合」。
    #   失败/异常不记 —— 否则一次发送故障会把同一事件永久钉成"投过了"，事件就再也发不出去。
    if not _nd_pre and not _dry_pre:
        if _delivered:
            sched_ledger_add(_ev_key, task, route.get("seat"), trigger, target_seat,
                             chat_id=info.get("chat_id"), rc=code, body=text,
                             note=("in_allowlist_but_selfreport_false" if _selfreport_conflict else None))
            _dedupe_log("投达记账", _ev_key, code, info.get("chat_id"), _new_sha)
        else:
            print("[sched-event] 未投达（rc=%s｜chat_id=%s）⇒ 不记台账，下次仍会重试"
                  % (code, info.get("chat_id") or "-"), file=sys.stderr)
            _dedupe_log("未投达不记账", _ev_key, code, info.get("chat_id"), _new_sha)
    return int(code) if str(code).lstrip("-").isdigit() else 0


def fold_triage(rows):
    """triage 按 task_id 折叠：**最后一条裁定**生效，但基础字段（owner/status/queued_at…）
    取最早那条——裁定行常常只带 adjudication/verdict_*，直接用最后一条会丢 owner
    （2026-11-23 00:29 沙箱实测：6 条全变 owner="" ⇒ 未映射）。"""
    base, last = {}, {}
    for r in rows:
        tid = r.get("task_id")
        if not tid:
            continue
        if tid not in base:
            base[tid] = r
        last[tid] = r
    out = {}
    for tid in last:
        merged = dict(base[tid])
        merged.update({k: v for k, v in last[tid].items() if v is not None})
        out[tid] = merged
    return out


def adjudicate(task_id, verdict, note="", by="VP"):
    """VP 的裁定写入 triage.jsonl —— 追加一行，不原地改（与台账 append-only 同纪律）。"""
    if verdict not in ADJ_VALUES:
        print(f"[adjudicate] verdict 必须是 {ADJ_VALUES}", file=sys.stderr); return 2
    rows = []
    try:
        rows = [json.loads(l) for l in open(TRIAGE, encoding="utf-8") if l.strip()]
    except FileNotFoundError:
        print("[adjudicate] 无 triage 文件", file=sys.stderr); return 2
    base = fold_triage(rows).get(task_id)
    if not base:
        print(f"[adjudicate] triage 里没有 {task_id}", file=sys.stderr); return 2
    row = {"task_id": task_id, "adjudication": verdict, "verdict_by": by, "verdict_note": note,
           "verdict_ts": now(), "source": "dispatch-poll --adjudicate",
           "owner": base.get("owner"), "status": base.get("status"), "reason": base.get("reason"),
           "queued_at": base.get("queued_at")}
    with open(TRIAGE, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"[adjudicate] {task_id} → {verdict}（by {by}）已追加；旧行保留，--audit 按最后一条折叠")
    return 0
# 只有"已裁决"的 triage 行才可自动入队；pending = VP 还没裁，入队等于替他裁（红线）
DECIDED = {"approved", "dispatch", "dispatched", "assigned", "retry"}


def seat_index():
    """席位 → session_id。

    真源（R8）：reports/smartag-roster.json 的 agents[]（键 ag/display/session）；
    兼容旧表：config/dispatch/roster.json 的 ags[]（键 id/name/session_id）。
    为什么要读两个：旧表只有 14 席，真源 28 席 ⇒ 只读旧表时「陈正齐」这类席位
    会 E_SEAT_UNRESOLVED（实测 2026-11-24 按席位派单失败），而它们本来就有会话。
    真源优先：同名冲突时以 smartag-roster 为准。
    """
    idx = {}
    try:
        d = json.load(open(os.path.join(BASE, "config/dispatch/roster.json"), encoding="utf-8"))
        for a in (d.get("ags") or []):
            if not isinstance(a, dict):
                continue
            sid = a.get("session_id")
            for k in (a.get("id"), a.get("name"), a.get("seat")):
                if k and sid:
                    idx[str(k)] = sid
    except Exception:
        pass
    try:
        d = json.load(open(os.path.join(BASE, "reports/smartag-roster.json"), encoding="utf-8"))
        for a in (d.get("agents") or []):
            if not isinstance(a, dict):
                continue
            sid = a.get("session") or a.get("session_id")
            if not sid:
                continue
            for k in (a.get("ag"), a.get("display"), a.get("rosterSeat")):
                if k:
                    idx[str(k)] = sid
    except Exception:
        pass
    # 分身外号索引（TSK-DEC-0491=A / TSK-GRV-0358 统一口径）：**只是兼容历史手抄席位名的寻址索引，
    # 不是调度器路由**。调度器路由的唯一真源是 config/dispatch/scheduler.json 的
    # active_scheduler.seat（见 scheduler_route()），**本索引不参与、也不得在此写死任何席位名**。
    # 为什么还要它：dispatch 链路读 roster 不读 clones，2026-11-24 实测"按分身名派单"会
    # E_SEAT_UNRESOLVED（clone 外号只有 run-layer 读）；并进来才让 --seat <分身名> 可寻址。
    # 两条口径不变：①真源优先 —— roster 已有的键不被分身覆盖；②**同名多会话不进索引**
    # （宁可解析失败，也不替调用方猜是哪一席）。
    try:
        d = json.load(open(os.path.join(BASE, "config/agnet/clones.json"), encoding="utf-8"))
        _by_name = {}
        for c in (d.get("clones") or []):
            if not isinstance(c, dict):
                continue
            sid = str(c.get("sid_current") or "").strip()
            if not sid:
                continue
            for k in (c.get("external_name"), c.get("alias")):
                if k:
                    _by_name.setdefault(str(k).strip(), set()).add(sid)
        for k, sids in _by_name.items():
            if k and len(sids) == 1 and k not in idx:
                idx[k] = next(iter(sids))
    except Exception:
        pass
    return idx


def _scope_ok(tid):
    """总裁 2026-12-01T16:24「先把非 STEP0 和测试 TASK 之外的都屏蔽掉」。
    真源 config/dispatch/sched-scope.json；本函数只读不写台账。
    返回 (bool, reason)。范围外 = 冻结（不投递），台账不动。
    环境变量 DISPATCH_SCOPE=off 可临时全开（排查用，需自报）。"""
    if os.environ.get("DISPATCH_SCOPE", "on").lower() == "off":
        return True, "scope-off"
    try:
        import importlib.util, pathlib as _p
        spec = importlib.util.spec_from_file_location("sched_scope", os.path.join(BASE, "tools/sched-scope.py"))
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        cfg, cards = m.load_cfg(), m.load_cards()
        if tid not in cards:
            return True, "not-in-ledger"
        side, why = m.decide(tid, cards[tid], cfg)
        return side == "in", why
    except Exception as e:
        return True, "scope-error:%s" % str(e)[:40]


def enqueue_from_triage(dry_run=False):
    """把"已裁决"的 triage 候选自动入队 —— 补 VP 那段机制里最容易漏的一跳。
    未裁决(pending)不自动入队：那是 VP 的裁决权，机制不替他裁。"""
    import re
    idx = seat_index()
    try:
        rows = list(fold_triage([json.loads(l) for l in open(TRIAGE, encoding="utf-8") if l.strip()]).values())
    except FileNotFoundError:
        print("[enqueue-from-triage] 无 triage 文件"); return 0
    queued = {e.get("task_id") for e in load_events() if e.get("ev") == "enqueue"}
    n_dec = n_ok = n_unmapped = n_pending = n_dup = n_outscope = 0
    enq_seats = []
    for r in rows:
        adj = (r.get("adjudication") or "").lower()
        if adj not in DECIDED:
            n_pending += 1
            continue
        n_dec += 1
        tid = r.get("task_id")
        _ok, _why = _scope_ok(tid)
        if not _ok:
            n_outscope += 1
            continue
        if not tid or tid in queued:
            continue
        seat = re.split(r"[（(]", r.get("owner") or "")[0].strip()
        sid = idx.get(seat)
        if not sid:
            n_unmapped += 1
            print(f"   ⚠️ 未映射 {tid} owner={seat}（roster 里找不到会话）")
            continue
        # 已完工守卫（00:29 实测发现：REQ-014 15:52 已有回执，却在 00:27 又被派一次）
        done_hit = glob.glob(os.path.join(BASE, "data/*/outbox", f"{tid}.json"))
        if done_hit:
            n_dup += 1
            rel = done_hit[0].replace(BASE + "/", "")
            print(f"   ⏭ 跳过 {tid}：已有回执 {rel}（可能已完工，不重复派）")
            if not dry_run:
                with open(TRIAGE, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"task_id": tid, "adjudication": "hold", "verdict_by": "dispatch-poll",
                                        "verdict_note": f"已有回执 {rel}，不重复派单（待人工确认是否已完工）",
                                        "verdict_ts": now(), "source": "dispatch-poll 已完工守卫"},
                                       ensure_ascii=False) + "\n")
            continue
        _bad = target_unresolved(sid)
        if _bad:
            n_dup += 1
            print(f"   ⛔ 跳过 {tid}：{_bad}")
            if not dry_run:
                with open(TRIAGE, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"task_id": tid, "adjudication": "hold", "verdict_by": "dispatch-poll",
                                        "verdict_note": _bad, "verdict_ts": now(),
                                        "source": "dispatch-poll 目标会话校验(TSK-DEL-0457)"},
                                       ensure_ascii=False) + "\n")
            continue
        n_ok += 1
        enq_seats.append(seat)
        if not dry_run:
            append({"ev": "enqueue", "task_id": tid, "target_seat": seat, "session_id": sid,
                    "spec_hash": None, "note": f"triage 已裁决({adj}) 自动入队", "ts": now()})
            with open(TRIAGE, "a", encoding="utf-8") as f:
                f.write(json.dumps({"task_id": tid, "adjudication": "dispatched", "verdict_by": "dispatch-poll",
                                    "verdict_note": f"已入队 → {seat}", "verdict_ts": now(),
                                    "source": "dispatch-poll --enqueue-from-triage"}, ensure_ascii=False) + "\n")
    if enq_seats and not dry_run:
        batch_identity_flag(enq_seats)
    print(f"[enqueue-from-triage] 范围外跳过 {n_outscope}（sched-scope；总裁 16:24 屏蔽令）")
    print(f"[enqueue-from-triage] 已裁决 {n_dec} / 自动入队 {n_ok} / 跳过(已有回执) {n_dup} / "
          f"未映射 {n_unmapped} / 仍待裁 {n_pending}" + ("（dry-run）" if dry_run else ""))
    return 0 if n_unmapped == 0 else 1


FLAGS = os.path.join(os.path.dirname(QUEUE), "dispatch-verify-flags.jsonl")


def batch_identity_flag(seats):
    """同席占比 >50% ⇒ 打「链路未真正验证」标记（VP 2026-11-23 00:29 判据）。
    理由：一批任务大部分投给同一席位时，等于只验了一条链路，不能算派单机制已通。"""
    if not seats:
        return None
    import collections
    c = collections.Counter(seats)
    top, n = c.most_common(1)[0]
    ratio = n / len(seats)
    flag = {"ts": now(), "batch": len(seats), "top_seat": top, "ratio": round(ratio, 2),
            "cross_seat_verified": ratio <= 0.5, "dist": dict(c)}
    if ratio > 0.5:
        os.makedirs(os.path.dirname(FLAGS), exist_ok=True)
        with open(FLAGS, "a", encoding="utf-8") as f:
            f.write(json.dumps(flag, ensure_ascii=False) + "\n")
        print(f"   ⚠️ 链路未真正验证：本批 {len(seats)} 条中 {n} 条投给「{top}」({ratio:.0%} > 50%)")
    return flag


def _dialog_count_after(path, t0):
    """目标会话在 t0 之后有多少条对话消息（L1 判据；不用 grep turn/end）。"""
    import subprocess
    try:
        raw = subprocess.run(["zstd", "-dc", path], capture_output=True, timeout=60).stdout.decode("utf-8", "replace")
    except Exception:
        return 0
    n = 0
    for line in raw.splitlines():
        try:
            ev = json.loads(line)
        except Exception:
            continue
        if str(ev.get("type") or "") not in ("user/message", "assistant/message"):
            continue
        t = ev.get("time") or ev.get("ts") or 0
        try:
            tt = float(t) / 1000 if float(t) > 1e11 else float(t)
        except Exception:
            continue
        if tt >= t0:
            n += 1
    return n


def _ledger_status(task_id):
    best = None
    try:
        for line in open(os.path.join(BASE, "data/task-registry.jsonl"), encoding="utf-8"):
            if task_id not in line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("id") == task_id or r.get("task_id") == task_id:
                best = r.get("status") or best
    except FileNotFoundError:
        pass
    return best


def receipts(limit=50):
    """L0 落盘 / L1 唤醒 / L2 处理 / L3 完工 四级计数（VP 提案 2026-11-23 09:07 §②）。
    只说「已回执 N」= 未验证；必须写清是哪一级。"""
    events = load_events()
    deliv, seen = {}, set()
    for e in reversed([x for x in events if x.get("ev") == "delivered"]):
        tid = e.get("task_id")
        if tid and tid not in seen:
            seen.add(tid); deliv[tid] = e
    rows = []
    for tid, e in list(deliv.items())[:limit]:
        sid, ts = e.get("session_id"), e.get("ts")
        try:
            t0 = datetime.fromisoformat(ts).timestamp()
        except Exception:
            t0 = 0
        path = None
        if sid:
            for d in glob.glob(os.path.join(SESS_DIR, "*", f"*{str(sid).replace('session-','')[:8]}*")):
                cand = os.path.join(d, "session.v4.jsonl.zstd")
                if os.path.exists(cand):
                    path = cand; break
        l0 = True
        l1 = bool(path) and _dialog_count_after(path, t0) > 0
        ob = glob.glob(os.path.join(BASE, "data/*/outbox", f"{tid}.json"))
        st = _ledger_status(tid)
        l2 = bool(ob) or st in ("in_progress", "closed", "verified", "done")
        l3 = False
        if ob:
            import subprocess
            # 2026-11-24 修：与 task-update.py C3 同源缺陷。只传 --task 会让 check-receipt 在
            # 无 owner 模式下选回执：同一 task 有多份回执（如 <task>-2ndseat-verify-*.json）时
            # 会按文件名兜底选一份，L3 完工率因此可能选到非本席那份。
            # target_seat 就在同一条记录上（下一行 rows.append 即用它），直接传。
            _cmd = [sys.executable, os.path.join(BASE, "tools/check-receipt.py"), "--task", tid]
            _seat = e.get("target_seat")
            if _seat:
                _cmd += ["--owner", str(_seat)]
            rc = subprocess.run(_cmd, capture_output=True, timeout=60).returncode
            l3 = rc == 0
        rows.append((tid, e.get("target_seat"), l0, l1, l2, l3, st))
    c = {k: sum(1 for r in rows if r[i]) for i, k in ((2, "L0"), (3, "L1"), (4, "L2"), (5, "L3"))}
    print(f"[receipts] 已投 {len(rows)} 条 → L0落盘={c['L0']} L1唤醒={c['L1']} L2处理={c['L2']} **L3完工={c['L3']}**")
    for tid, seat, l0, l1, l2, l3, st in rows:
        lvl = "L3" if l3 else "L2" if l2 else "L1" if l1 else "L0"
        mark = {"L3": "✅", "L2": "🟡", "L1": "👀", "L0": "😴"}[lvl]
        print(f"   {mark} {lvl} {tid} → {seat} 台账={st or '-'}")
    return 0 if c["L3"] == len(rows) else 1


def load_schedule():
    if not os.path.exists(SCHEDULE):
        return []
    out = []
    with open(SCHEDULE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def fold_schedule(events):
    """周期任务登记表折叠 → {task_id: entry}；unschedule 之后即失效（历史行不改）。"""
    cur = {}
    for e in events:
        tid = e.get("task_id") or ""
        if not tid:
            continue
        if e.get("ev") == "schedule":
            cur[tid] = {"task_id": tid, "every_sec": int(e.get("every_sec") or 0),
                        "target_seat": e.get("target_seat"), "session_id": e.get("session_id"),
                        "note": e.get("note") or "", "since": e.get("ts"),
                        # TSK-DEL-0441 AC-3：复核命令随登记表可重建（老行缺字段 ⇒ 空串，不报错）
                        "recheck_cmd": e.get("recheck_cmd") or "",
                        # 2026-11-24 19:19：paused 支持。
                        # 理由：判据② 要求「有持久登记表，timer 停了必须报红」，而真实登记一行 = 周期派单花令牌，
                        # 派什么给谁不能由我定（TSK-DEC-0488 待裁）。没有 paused 就只能把 ② 降档成"只打印不判"
                        # —— 独立复核（陈正齐 RL-1）正是指这一点。enabled=false 让登记表真实存在且可重建，
                        # 同时零派单，判据② 不必降档。
                        "enabled": e.get("enabled", True),
                        "last_enqueue_ts": e.get("ts")}
        elif e.get("ev") in ("schedule-fired", "schedule-quiet"):
            # schedule-quiet：本机监控已留痕且无异常，节拍照推进，但不入队、不唤醒。
            if tid in cur:
                cur[tid]["last_enqueue_ts"] = e.get("ts")
        elif e.get("ev") == "unschedule":
            cur.pop(tid, None)
    return cur


def schedule_add(task_id, seat, session, every_sec, note="", paused=False, recheck_cmd=""):
    """登记/更新一个周期任务。判据：同一 task 已在表中 ⇒ rc=3（不重复登记）；目标解析不了 ⇒ rc=10。
    TSK-DEL-0441 AC-3：recheck_cmd 随登记行落盘（调用方已保证非空；此处再兜一层）。"""
    sid, err = resolve_session(session, seat)
    if err:
        print(err, file=sys.stderr); return 10
    bad = target_unresolved(sid)
    if bad:
        print(bad, file=sys.stderr); return 10
    if int(every_sec) < 60:
        print("E_BAD_DUR: --every 最小 60 秒（<60 会把队列打爆）", file=sys.stderr); return 2
    if not (recheck_cmd or "").strip():
        print("E_RECHECK_CMD_REQUIRED: 周期登记必须带复核命令（TSK-DEL-0441 AC-3）", file=sys.stderr)
        return 2
    cur = fold_schedule(load_schedule())
    if task_id in cur:
        print("E_DUPLICATE_SCHEDULE: %s 已在周期登记表（every=%ss，session=%s）⇒ 先 --unschedule"
              % (task_id, cur[task_id]["every_sec"], cur[task_id]["session_id"]), file=sys.stderr)
        return 3
    with open(SCHEDULE, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ev": "schedule", "task_id": task_id, "target_seat": seat,
                            "session_id": sid, "every_sec": int(every_sec),
                            "enabled": (not paused),
                            "recheck_cmd": (recheck_cmd or "").strip(),
                            "note": note, "ts": now()}, ensure_ascii=False) + "\n")
    print("[schedule] %s → %s/每 %ss（session=%s，recheck=%s）%s"
          % (task_id, seat or sid, every_sec, sid, (recheck_cmd or "").strip()[:60],
             "  ⏸ paused（登记但不派单）" if paused else ""))
    return 0


def schedule_remove(task_id):
    cur = fold_schedule(load_schedule())
    if task_id not in cur:
        print("E_NO_SUCH_TASK: %s 不在周期登记表" % task_id, file=sys.stderr); return 3
    with open(SCHEDULE, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ev": "unschedule", "task_id": task_id, "ts": now()},
                           ensure_ascii=False) + "\n")
    print("[unschedule] %s" % task_id)
    return 0


def timer_active(unit=None):
    """周期任务能不能跑，取决于 timer 活着。**这条必须能被判红**：
    timer 被停/会话换了之后，登记表里的任务会静默不再触发（AC-2 失败现象）。"""
    forced = os.environ.get("DISPATCH_TIMER_STATE")
    if forced in ("active", "inactive", "unknown"):
        return forced
    unit = unit or TIMER_UNIT
    try:
        import subprocess
        r = subprocess.run(["systemctl", "--user", "is-active", unit],
                           capture_output=True, text=True, timeout=15)
        st = (r.stdout or "").strip()
        return st if st in ("active", "inactive", "failed") else "unknown"
    except Exception:
        return "unknown"


def schedule_due(nowdt=None):
    cur = fold_schedule(load_schedule())
    nowdt = nowdt or datetime.now(TZ)
    due = []
    for tid, e in cur.items():
        if e.get("enabled") is False:
            continue                      # paused：登记但不派单（可 @ 恢复）
        try:
            last = datetime.fromisoformat(e["last_enqueue_ts"])
        except Exception:
            last = nowdt
        if (nowdt - last).total_seconds() >= e["every_sec"]:
            due.append(e)
    return due


def schedule_open():
    """--open：周期任务现状 + timer 存活。timer 不活而登记表非空 ⇒ rc=1（必须报红）。"""
    cur = fold_schedule(load_schedule())
    st = timer_active()
    print("周期登记表 %s" % SCHEDULE)
    print("  timer %s = %s" % (TIMER_UNIT, st))
    # 2026-11-24 17:28 修：原来「登记表为空 ⇒ return 0」抢在 timer 检查之前，
    # 于是「登记表压根没建 + timer 已停」这种情况 rc=0 —— 正是判据②要抓的静默失败。
    if st != "active":
        # ★ 2026-12-02 06:4x：把「按令停」与「故障停」在输出里分开（判据②仍报红，红是工作状态）。
        #   没有这条区分时，一次真的 timer 崩溃会被"反正是按令停的"糊过去。
        _hold = None
        try:
            # 停摆明账在 config/dispatch/timer-holds.json（不是 data/ 下；此处原先写成 SCHEDULE 同级 ⇒ 读不到）
            with open(os.environ.get("TIMER_HOLDS")
                      or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                      "config", "dispatch", "timer-holds.json"), encoding="utf-8") as _f:
                _holds = json.load(_f).get("holds", {}) or {}
                # 容错：登记表里可能写的是不带 dptest- 前缀的短名
                _hold = _holds.get(TIMER_UNIT) or next(
                    (v for k, v in _holds.items() if TIMER_UNIT.endswith(k) or k.endswith(TIMER_UNIT)), None)
        except Exception:
            _hold = None
        _why = ("按令停（%s by %s：%s）⇒ 判据②仍报红，但这不是故障" % (_hold.get("since"), _hold.get("by"), _hold.get("reason"))
                if _hold else "❗无停摆登记 ⇒ 视为故障（要查为什么停的）")
        print("  ❌ E_TIMER_DEAD: timer %s = %s ⇒ 周期调度不会自动触发%s\n      停摆性质：%s"
              % (TIMER_UNIT, st, ("（登记表 %d 个周期任务）" % len(cur)) if cur else "（登记表为空/未创建）", _why),
              file=sys.stderr)
        return 1
    if not cur:
        print("  （空）")
    nowdt = datetime.now(TZ)
    bad = 0
    for tid, e in sorted(cur.items()):
        try:
            last = datetime.fromisoformat(e["last_enqueue_ts"])
            age = int((nowdt - last).total_seconds())
        except Exception:
            age = -1
        over = age >= e["every_sec"] if age >= 0 else True
        if e.get("enabled") is False:
            over = False                  # paused 永不到期
            flag = "⏸"
        else:
            flag = "⏰" if over else "✅"
        print("  %s %s → %s 每 %ss（上次入队 %ss 前）%s%s"
              % (flag, tid, e.get("target_seat") or e.get("session_id"), e["every_sec"], age,
                 "  ← 已到期" if over else "",
                 "  recheck=%s" % (e.get("recheck_cmd") or "（无）") if e.get("recheck_cmd") else ""))
        if over:
            bad += 1
    if bad:
        print("  ⚠️ %d 个周期任务已到期（下一次 --once 会补投）" % bad)
    # ── TSK-DEL-0441 AC-4：未闭环总表，按滞留时长排序（滞留最久的排第一）。
    #    失败现象 = 按 id/登记顺序排，最久没动的单永远看不见。
    #    红判据 = 注入两条不同滞留时长的单，输出首行必须是滞留更久的那条。
    #    口径：队列折叠后 status ∈ {queued, delivered, waiting, failed, dead_target} 视为未闭环；
    #    completed / cancelled / abandoned 视为已了结，不进总表。滞留时长 = now - enqueued_at。
    print("未闭环总表（按滞留时长排序，最久在前）：")
    try:
        items = fold(load_events())
    except Exception as ex:                                       # noqa: BLE001
        print("  （队列读不到：%s ⇒ 本表按空处理，不冒充没有单）" % ex)
        items = {}
    OPEN_STATES = ("queued", "delivered", "waiting", "failed", "dead_target")
    rows_open = []
    for it in items.values():
        if it.get("status") not in OPEN_STATES:
            continue
        age_s = -1
        try:
            age_s = int((nowdt - datetime.fromisoformat(it.get("enqueued_at") or it.get("ts") or "")).total_seconds())
        except Exception:
            pass
        rows_open.append((age_s, it))
    # 滞留久的在前；时长未知的排最后（不冒充"刚入队"）；同时长按 task_id 稳定排序
    rows_open.sort(key=lambda r: (-(r[0] if r[0] >= 0 else -1), str(r[1].get("task_id") or "")))
    if not rows_open:
        print("  （无未闭环单）")
    for age_s, it in rows_open[:20]:
        print("  ⏳ %s → %s  state=%s  滞留=%s"
              % (it.get("task_id"), it.get("target_seat") or it.get("session_id") or "?",
                 it.get("status"),
                 ("%d 分钟" % (age_s // 60)) if age_s >= 0 else "未知"))
    if len(rows_open) > 20:
        print("  … 另有 %d 条（--status 看全量）" % (len(rows_open) - 20))
    return 0


def _cycle_key(entry, ts):
    """周期轮次键：同一个周期窗口内唯一，跨窗口不同。

    2026-11-25 DP：周期任务的去重必须按「轮」算，不能按「指纹永久相等」算。
    """
    every = max(60, int(entry.get("every_sec") or 0))
    try:
        base = datetime.fromisoformat(ts).timestamp()
    except Exception:
        base = datetime.now(TZ).timestamp()
    return "cycle-%d" % int(base // every)


def heartbeat_alert(task_id):
    """STEP0 心跳先在本机留痕。返回 (quiet, summary)。

    quiet=True：run-monitor-line 退出码 0（无僵尸、无卡住、节拍没断），不必唤醒会话。
    命令跑不起来或退出码非 0：当有事，交给原入队路径叫醒人。
    其他周期任务返回 None，不经过这道门。
    """
    if task_id != "STEP0-HEARTBEAT":
        return None
    script = os.path.join(BASE, "tools/run-monitor-line.py")
    try:
        p = subprocess.run([sys.executable, script, "--append"],
                           capture_output=True, text=True, timeout=60)
    except Exception as ex:
        return False, "监控命令没有跑起来：%s" % ex
    text = (p.stdout or "").strip()
    summary = text.splitlines()[0] if text else ((p.stderr or "").strip()[:200] or "无输出")
    return p.returncode == 0, summary


def schedule_fire(dry_run=False):
    """把到期的周期任务重新入队（幂等：**本轮**同指纹还在队列里就不重复入队）。

    STEP0（TSK-GRV-0358）：**周期触发 = 一次调度事件** ⇒ 入队后必须把事件投给登记表里的
    active_scheduler（收件人从 config/dispatch/scheduler.json 读，不是硬编码）。
    路由不可用 ⇒ 抛 SchedRouteError 且**一个周期单都不入队**（fail-closed，不许静默继续）。
    """
    due = schedule_due()
    if not due:
        return 0
    route = scheduler_route()          # fail-closed：先证明知道投给谁，再动队列
    n = 0
    for e in due:
        tid = e["task_id"]
        sid = e.get("session_id")
        ts = now()
        cyc = _cycle_key(e, ts)
        # 2026-11-25 DP 修：原实现 queued_duplicate 把 delivered 也算「未终结」，
        # 于是周期任务**第一次投递成功后，每一轮都被判重跳过**，而登记表照样写 schedule-fired。
        # 实测 STEP0-HEARTBEAT：03:44 投递成功 → 04:17 / 04:49 两次「触发」只写 fired 没投
        # ⇒ 心跳静默死了 85 分钟，而 --open 与登记表都显示「正常在上次入队 19s 前」。
        # 修法：每轮带自己的 spec_hash（cycle-N），跨轮指纹天然不同、同轮仍能挡重复；
        #      跳过时写 schedule-skipped（**不再冒充 fired**），last_enqueue_ts 只由真入队推进。
        dup = queued_duplicate(load_events(), tid, sid, spec_hash=cyc)
        if dup:
            if not dry_run:
                with open(SCHEDULE, "a", encoding="utf-8") as f:
                    # 2026-11-25 DP：登记表是"换会话可重建"的唯一真源（判据②），
                    # 原先只写 ev/task_id/ts/cycle ⇒ 重读出来 seat/sid/every_sec 全丢，
                    # 实测 STEP0-HEARTBEAT 有 18 行 seat=None（重建后不知道派给谁）。
                    f.write(json.dumps({"ev": "schedule-skipped", "task_id": tid, "ts": ts,
                                        "cycle": cyc, "reason": "本轮已入队，跳过",
                                        "target_seat": e.get("target_seat"),
                                        "session_id": sid, "every_sec": e.get("every_sec"),
                                        "note": e.get("note") or ""},
                                       ensure_ascii=False) + "\n")
            continue
        if dry_run:
            print("  [dry] 会触发周期任务 %s → %s" % (tid, e.get("target_seat") or sid))
            n += 1
            continue
        # STEP0 心跳：监控退出码 0 只推进节拍，不入队、不唤醒。非 0 才走下面的投递。
        if tid == "STEP0-HEARTBEAT":
            quiet, summary = heartbeat_alert(tid)
            if quiet:
                with open(SCHEDULE, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"ev": "schedule-quiet", "task_id": tid, "ts": ts,
                                        "cycle": cyc, "target_seat": e.get("target_seat"),
                                        "session_id": sid, "every_sec": e.get("every_sec"),
                                        "note": (summary or "")[:300]},
                                       ensure_ascii=False) + "\n")
                print("  [schedule] 无异常，不唤醒 %s（%s）" % (tid, cyc))
                continue
        append({"ev": "enqueue", "task_id": tid, "target_seat": e.get("target_seat"),
                "session_id": sid, "spec_hash": cyc,
                "note": (e.get("note") or "") + "（周期触发）", "ts": ts})
        with open(SCHEDULE, "a", encoding="utf-8") as f:
            # 同 schedule-skipped：登记表要能重建出"派给谁、多久一次"，否则判据②只是纸面成立
            f.write(json.dumps({"ev": "schedule-fired", "task_id": tid, "ts": ts, "cycle": cyc,
                                "target_seat": e.get("target_seat"), "session_id": sid,
                                "every_sec": e.get("every_sec"), "note": e.get("note") or ""},
                               ensure_ascii=False) + "\n")
        print("  [schedule] 到期触发 %s → %s（%s）" % (tid, e.get("target_seat") or sid, cyc))
        # STEP0：周期触发同样要把调度事件投给登记表里的调度器（收件人不写死在这里）
        emit_scheduler_event(tid, trigger="dispatch-poll --once（周期触发 %s）" % cyc, route=route,
                             # ★ 2026-12-02 02:3x（STEP2 判据件 S11 抓到）：这里原本用 `it`，
                             #   而循环变量叫 `e` ⇒ **每个周期任务真到期投递时必抛 NameError**，
                             #   被外层 except 吞掉 ⇒ 周期调度整条腿静默死亡，界面/登记表全是"已触发"。
                             target_seat=(e.get("seat") or e.get("target_seat")))
        n += 1
    return n


AUTOPICK_CATEGORIES = ("DEL", "GRV")


def registry_tail():
    """台账 → {task_id: 最后一行}（台账 append-only，最后一行才是现状）。"""
    last = {}
    with open(REGISTRY, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            tid = d.get("id") or d.get("task_id")
            if tid:
                last[tid] = d
    return last


def autopick(limit=3, dry_run=False):
    """自动挑单：从台账里挑「真的可执行」的单入队，不再靠人一个个报 task_id。

    判据（全部满足才挑，缺一条就跳过并留下原因，不许静默丢单）：
      status == open            —— 其它态各有人管，自动派等于绕过执裁
      category ∈ (DEL, GRV)     —— 执行类才自动派；GOV/DEC 需裁决，不派
      blocked_by 为空           —— 依赖没清就派，等于制造 session_busy
      owner_seat 能解析到会话   —— 解析不了就报 E_SEAT_UNRESOLVED 的席位清单，不猜
      队列里没有同指纹未清项    —— 已投未醒的先交给 --nudge，不重复入队
    退出码：0 正常（含"没有可挑的"）；3 台账读不了（不许当成"没活干"）
    """
    try:
        last = registry_tail()
    except Exception as e:
        print("E_REGISTRY_UNREADABLE: %s（%s）" % (REGISTRY, e), file=sys.stderr)
        return 3
    events = load_events()
    idx = seat_index()
    picked, skip = [], {"blocked_by": 0, "not_exec": 0, "status": 0, "no_seat": 0,
                        "dup": 0, "already": 0}
    for tid in sorted(last):
        row = last[tid]
        st = str(row.get("status") or "")
        if st != "open":
            skip["status"] += 1
            continue
        if str(row.get("category") or "DEL").upper() not in AUTOPICK_CATEGORIES:
            skip["not_exec"] += 1
            continue
        if row.get("blocked_by"):
            skip["blocked_by"] += 1
            continue
        seat = str(row.get("owner_seat") or "")
        sid = idx.get(seat) or idx.get(seat.split("(")[0].strip())
        if not sid or not session_state(sid) == "alive":
            skip["no_seat"] += 1
            continue
        it = {"task_id": tid, "session_id": sid, "target_seat": seat,
              "spec_hash": row.get("spec_hash") or "-"}
        if already_delivered(events, it):
            skip["already"] += 1
            continue
        if queued_duplicate(events, tid, sid):
            skip["dup"] += 1
            continue
        if len(picked) >= limit:
            break
        picked.append((tid, seat, sid, row.get("title") or ""))

    print("[autopick] 台账 %s｜可执行候选 %d｜跳过 %s"
          % (REGISTRY, len(picked), {k: v for k, v in skip.items() if v}))
    for tid, seat, sid, title in picked:
        if dry_run:
            print("  [dry] 会派 %s → %s（%s）" % (tid, seat, str(title)[:40]))
            continue
        append({"ev": "enqueue", "task_id": tid, "target_seat": seat, "session_id": sid,
                "spec_hash": "-", "note": "autopick：台账 open 且可执行", "ts": now()})
        print("  [pick] %s → %s（session=%s）" % (tid, seat, sid))
    if not picked:
        print("  （没有可挑的：要么都投过了，要么都卡在依赖/席位解析上）")
    return 0


def nudge(task_id, seat=None, session=None, note=""):
    """nudge：对「已投未醒」的任务再叫一次（不新增队列项，只补一条投递事件）。

    错误码（AC-2 要求四接口各≥1 个可触发错误码）：
      E_SEAT_UNRESOLVED / E_SEAT_AMBIGUOUS  席位解析不了
      E_NO_SUCH_TASK                        队列里没有这个 task（先 --enqueue）
      E_TARGET_UNRESOLVED                   目标会话不在/已归档
    """
    sid, err = resolve_session(session, seat)
    if err:
        print(err, file=sys.stderr); return 10
    items = fold(load_events())
    it = items.get(task_id)
    if not it:
        print("E_NO_SUCH_TASK: %s 不在调度队列（先 --enqueue --task %s --seat …）"
              % (task_id, task_id), file=sys.stderr)
        return 3
    bad = target_unresolved(sid)
    if bad:
        print(bad, file=sys.stderr); return 10
    msg = {"ev": "nudge", "task_id": task_id, "session_id": sid, "target_seat": seat,
           "note": note or "提醒：该 TASK 尚未接单（dispatch-poll --wakes 报未醒）", "ts": now()}
    append(msg)
    ok, derr = deliver({"task_id": task_id, "session_id": sid,
                        "note": msg["note"]})
    if not ok:
        print("E_DELIVER_FAILED: %s（rc=11）" % derr, file=sys.stderr); return 11
    print("[nudge] %s → %s（session=%s）" % (task_id, seat or sid, sid))
    return 0


def record_direct(task_id, seat=None, session=None, note=""):
    """TSK-DEL-0441 T4（直发覆盖）：不经调度队列的直发登记接口。

    背景：session_send 直发原本不落任何事件 ⇒ --wakes（接单确认）永远看不到它
    （T4 FAIL 判据：直发单一律不可见）。合法修法不是去扫会话日志猜（任何一次
    提及都会被误判成接单），而是给一个固定接口面（R-20261188）：直发之后登记
    一条 direct_delivered 事件。--wakes 对它的接单判定与队列投递完全同口径
    （目标会话在 ts 之后必须有提到该 task 的对话）⇒ 登记 ≠ 接单，fail-closed 不变。

    为什么不复用 ev=delivered：delivered 是队列投递词汇，--delivery-audit（D-1）
    要求每条 delivered 在 chats.jsonl 有真实投递证据；直发登记不走 ag-chat，
    复用会给审计制造新的红灯源。故独立事件类型，fold() 不认它（不改队列状态）。
    """
    sid, err = resolve_session(session, seat)
    if err:
        print(err, file=sys.stderr); return 10
    ev = {"ev": "direct_delivered", "task_id": task_id, "session_id": sid,
          "target_seat": seat, "delivered_via": "direct", "note": note, "ts": now()}
    append(ev)
    print("[record-direct] 已登记直发 %s → %s（session=%s，delivered_via=direct）"
          % (task_id, seat or sid, sid))
    print("[record-direct] 登记 ≠ 接单：--wakes 仍按「目标会话在 ts 之后有无提到该 task 的对话」判定")
    return 0


RUNS = os.environ.get("DISPATCH_RUNS") or os.path.join(BASE, "data/dispatch/runs.jsonl")


def runs_for_task(task_id, since_ts=None):
    """RUN 表里有没有这个 task 的执行记录（有 run = 目标会话真的为它转过一轮）。"""
    n = 0
    if not os.path.exists(RUNS):
        return 0
    try:
        for line in open(RUNS, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if str(r.get("task") or r.get("task_id") or "") != task_id:
                continue
            if since_ts:
                try:
                    if str(r.get("started_at") or "") < since_ts:
                        continue
                except Exception:
                    pass
            n += 1
    except Exception:
        return 0
    return n


def verify_wakes(minutes=10, strict=False, require_mention=True):
    """投递 ≠ 被叫醒。对每条 delivered，看目标会话在投递时刻之后有没有**为这个 task** 转过一轮。

    判据（2026-11-24 收紧，原实现太松）：ack 必须是「目标会话真的产生该 task 的 turn」，三条任一即算：
      a) 投递后的 user/assistant 消息正文里点名 task_id；
      b) RUN 表里出现该 task 的执行记录（会话真的为它跑了一轮）；
      c) 非 require_mention 模式下退回旧口径（有消息就算醒）——仅作兼容，不用于验收。
    于是未醒分两类，都算失败：
      silent   投递后零新增对话（消息到了，人没被叫醒）
      off_topic 有新增对话但没提这个 task（人醒了，但没接这单）
    """
    import subprocess
    events = load_events()
    deliv = {}
    for e in events:
        # TSK-DEL-0441 T4：direct_delivered（--record-direct 登记的直发）与队列投递同口径受检
        if e.get("ev") in ("delivered", "direct_delivered"):
            deliv[e["task_id"]] = e
    silent, woke, unknown, off_topic = [], [], [], []
    for tid, e in deliv.items():
        sid = e.get("session_id")
        ts = e.get("ts")
        if not sid or not ts:
            unknown.append((tid, "无 session_id/ts"))
            continue
        path = None
        for d in glob.glob(os.path.join(SESS_DIR, "*", f"*{str(sid).replace('session-','')[:8]}*")):
            cand = os.path.join(d, "session.v4.jsonl.zstd")
            if os.path.exists(cand):
                path = cand; break
        if not path:
            unknown.append((tid, "找不到会话文件")); continue
        try:
            out = subprocess.run(["zstd", "-dc", path], capture_output=True, timeout=60).stdout.decode("utf-8", "replace")
        except Exception as ex:
            unknown.append((tid, f"读取失败 {ex}")); continue
        try:
            t0 = datetime.fromisoformat(ts).timestamp()
        except Exception:
            unknown.append((tid, "ts 解析失败")); continue
        after = mention = 0
        for line in out.splitlines():
            try:
                ev = json.loads(line)
            except Exception:
                continue
            t = ev.get("time") or ev.get("ts") or 0
            try:
                tt = float(t) / 1000 if float(t) > 1e11 else float(t)
            except Exception:
                continue
            # 只算"有人说话"的事件：会话里其它事件（配置/状态/工具调用）不代表被叫醒
            if tt >= t0 and str(ev.get("type") or "") in ("user/message", "assistant/message"):
                after += 1
                txt = json.dumps(ev, ensure_ascii=False)
                if tid and tid in txt:
                    mention += 1
        # a/b/c 三选一（见 docstring）：没点名也可能是因为 RUN 表里有这个 task 的执行记录
        if mention or (after and not require_mention) or runs_for_task(tid, ts):
            woke.append((tid, sid, after))
        elif after:
            off_topic.append((tid, sid, after))
        else:
            silent.append((tid, sid, after))
    print(f"[wakes] 已投 {len(deliv)} 条 → 已接单 {len(woke)} / **未醒 {len(silent)}** / "
          f"**醒了没接单 {len(off_topic)}** / 无法判定 {len(unknown)}")
    for tid, sid, n in silent:
        print(f"   😴 {tid} → {str(sid)[:22]}… 投递后零新增事件（消息到了，人没被叫醒）")
    for tid, sid, n in off_topic:
        print(f"   💤 {tid} → {str(sid)[:22]}… 有 {n} 条新对话但**没提这个 task_id**（醒了没接单）")
    for tid, why in unknown:
        print(f"   ❔ {tid}: {why}")
    if silent or off_topic:
        return 1
    if unknown and strict:
        print(f"[wakes] --strict：{len(unknown)} 条无法判定 ⇒ 按未确认失败处理", file=sys.stderr)
        return 1
    return 0


def audit():
    """机制自证：triage 里 adjudication=pending 的任务，有多少还没入队（=VP 尚未按机制调度）。"""
    rows = []
    try:
        with open(TRIAGE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        print("[audit] 无 triage 文件"); return 0
    folded = fold_triage(rows)
    pend = [r for r in folded.values() if (r.get("adjudication") or "pending") == "pending"]
    def _cnt(*vals):
        return len([r for r in folded.values() if (r.get("adjudication") or "") in vals])
    if _cnt("hold", "close", "reject", "rerun"):
        print(f"[audit] 已裁：hold={_cnt('hold')} reject={_cnt('reject')} rerun={_cnt('rerun')} "
              f"close={_cnt('close')}（均不计入未入队）")
    queued_ids = {e.get("task_id") for e in load_events() if e.get("ev") == "enqueue"}
    missing = [e for e in pend if e.get("task_id") not in queued_ids]
    nowdt = datetime.now(TZ)
    def age_h(e):
        try:
            return round((nowdt - datetime.fromisoformat(e["queued_at"])).total_seconds() / 3600, 1)
        except Exception:
            return None
    ages = [a for a in (age_h(e) for e in missing) if a is not None]
    print(f"[audit] triage pending={len(pend)} 已入队={len(pend)-len(missing)} "
          f"**未入队={len(missing)}** 最老={max(ages) if ages else 0}h")
    for e in sorted(missing, key=lambda x: age_h(x) or 0, reverse=True)[:5]:
        print(f"   · {e.get('task_id')}  {e.get('status')}  {age_h(e)}h  {e.get('reason')}")
    return len(missing)


def registry_task_status(task_id):
    """TSK-DEL-0570 ③：台账里这条单的最新 status（append-only，最后一行赢）。

    返回 (status, note)。台账里没有这条单（或台账文件不存在）⇒ (None, "")，
    此时**不拦**入队——门禁只管「台账已知且 status != open」的单；
    非台账单（临时派单/演练单）不受本门禁约束。
    """
    path = os.environ.get("DISPATCH_REGISTRY") or os.environ.get("TASK_REGISTRY") or REGISTRY
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
    except FileNotFoundError:
        return None, ""
    except OSError:
        return None, ""
    hit = None
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("id") == task_id or r.get("task_id") == task_id:
            hit = r
    if hit is None:
        return None, ""
    # ★★ 2026-11-29T14:33 实测崩溃：台账里 `ruling` / `note` 不一定是**字符串** ——
    #   有的是 dict（如 ruling={"by":…,"text":…}）⇒ `[:100]` 抛
    #   `KeyError: slice(None, 100, None)`，整个 --enqueue 挂掉并返回 rc=1。
    #   症状极具误导性：调用方看到的是"投递失败"，实际是**读台账时把 dict 当字符串切**。
    #   判据：**跨字段取值必须先证明类型**；"能切片"不是类型判据，切片失败时报的也不是类型错。
    _info = hit.get("ruling") or hit.get("waiting_on") or hit.get("note") or ""
    if not isinstance(_info, str):
        try:
            _info = json.dumps(_info, ensure_ascii=False)
        except (TypeError, ValueError):
            _info = str(_info)
    note = _info[:100]
    return str(hit.get("status") or ""), note


# ─────────────────────────────────────────────────────────────────────────────
# TSK-DEL-0919：**投递倍数尺子**（CTO chat-20261204-190649-91e672 给的口径）
#   对同一类事件统计「总行数 / 唯一对象数」：==1 正常；>1 就是重复投递，比值=投递倍数。
#   ★ 本尺子必须先剔掉「影子行」（ag-chat `--no-deliver`：只写摘要行、没有真投）——
#     影子行不是投递，把它算进去会把倍数虚高，也会把"没投出去"误读成"投了 N 次"。
#     实测（2026-12-04）：chats.jsonl 里 209 行 [调度事件]，其中 159 行影子、50 行真投。
#   白名单：确有真实重复事件的对象（每轮都该重投的周期任务）必须显式列，且带理由。
# ─────────────────────────────────────────────────────────────────────────────
SCHED_MARK_PREFIX = "【未声明来意】[调度事件]"


def _sched_event_rows(path=None, since=None):
    """真投的调度事件行（剔影子行）。返回 [(task_id, body_sha16, row)]。"""
    p = path or os.environ.get("AGCHAT_STORE") or os.path.join(BASE, "data", "dispatch", "chats.jsonl")
    out = []
    try:
        f = open(p, encoding="utf-8")
    except OSError:
        return None
    with f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            text = r.get("text") or ""
            if not text.lstrip().startswith(SCHED_MARK_PREFIX):
                continue                       # 只在正文里"提到"这四个字的不算（误匹配）
            if (r.get("send_args") or {}).get("no_deliver"):
                continue                       # 影子行：没有真投
            m = re.search(r"任务=(TSK-[A-Za-z0-9\-]+)", text)
            if not m:
                continue
            if since and str(r.get("sent_at") or "") < str(since):
                continue
            out.append((m.group(1), sched_body_sha16(text), r))
    return out


def _sched_shadow_rows(path=None, since=None):
    """影子行（ag-chat `--no-deliver`）：写了 chats.jsonl，但**没投、也没记账**。
    ★ 为什么必须单列（2026-12-04 21:0x 实测）：生产节拍那次跑在 DISPATCH_SCHED_EVENT_NO_DELIVER=1
      的环境里 ⇒ 20:10/20:27/20:59 三轮"发送"全是影子行：对方没收到、台账 0 行、下一轮又"发"。
      尺子按设计剔除影子行 ⇒ 判定域只剩手造样本 ⇒ **1.00 假绿**。
      ⇒ 影子行数必须打进三格，否则"静"与"没跑"永远分不清。
    """
    p = path or os.environ.get("AGCHAT_STORE") or os.path.join(BASE, "data", "dispatch", "chats.jsonl")
    n = 0
    try:
        f = open(p, encoding="utf-8")
    except OSError:
        return 0
    with f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            text = r.get("text") or ""
            if not text.lstrip().startswith(SCHED_MARK_PREFIX):
                continue
            if not (r.get("send_args") or {}).get("no_deliver"):
                continue
            if since and str(r.get("sent_at") or "") < str(since):
                continue
            n += 1
    return n


SCHED_DEDUPE_BASELINE = os.path.join(BASE, "data/dispatch/sched-dedupe-baseline.json")


def _dedupe_baseline(path=None):
    """去重判据的**基线**（只判基线之后的投递）。

    ★ 为什么必须有（2026-12-04 20:2x，CTO 20:03 验收口径）：行是 append-only 的证据，
    修好代码也**不会**让已经投出去的 233 行消失 ⇒ 拿全量算倍数永远 8.33，永远红。
    但把全量洗成 1.00 就是脱敏式修法。唯一诚实做法与 claims/facts 同款：
      **存量只统计（声明出来、不判）｜增量（基线之后）必须 1.00，否则红**。
    基线不写死常量，落成件（谁定的、为什么、什么时候），可复核。
    """
    p = path or SCHED_DEDUPE_BASELINE
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def cmd_dup_ratio(a):
    # 夹具（显式给了 --dup-file）默认**不**套生产基线，否则夹具会被生产基线判成"无样本"⇒不可判
    _is_fixture = bool(getattr(a, "dup_file", None))
    _base = {} if _is_fixture else (_dedupe_baseline(getattr(a, "dup_baseline_file", None)) or {})
    _bts = (getattr(a, "dup_baseline", None) or _base.get("baseline_ts") or "").strip()
    rows = _sched_event_rows(getattr(a, "dup_file", None), getattr(a, "dup_since", None))
    if rows is None:
        print("UNJUDGEABLE: chats.jsonl 读不到（空集不许绿）⇒ rc=2", file=sys.stderr)
        return 2
    stock, live = [], []
    if _bts:
        for tid, sha, r in rows:
            (live if str(r.get("sent_at") or "") >= _bts else stock).append((tid, sha, r))
        def _r(xs):
            objs = {}
            for t, sh, _r_ in xs:
                objs.setdefault(t, []).append(sh)
            return (float(len(xs)) / len(objs)) if objs else 0.0, objs
        _sr, sobj = _r(stock)
        print("【存量·只统计不判】基线 %s 之前的真投行 = %d 行 / %d 个对象 = %.2f 倍" %
              (_bts, len(stock), len(sobj), _sr))
        if _base.get("reason"):
            print("        理由（件 %s）：%s" % (os.path.basename(SCHED_DEDUPE_BASELINE),
                                              str(_base.get("reason"))[:120]))
        rows = live          # ← 只判增量
    _shadow = _sched_shadow_rows(getattr(a, "dup_file", None),
                                 getattr(a, "dup_since", None) or (_bts or None))
    if not rows:
        _hint = ""
        if _shadow:
            # ★ 这一句是给"静"与"没跑"分家的：影子行 = 有日志、没投递、没记账
            _hint = ("｜另发现 **%d 条影子行**（--no-deliver：不投递、不记账）⇒ 那是「假装发」，"
                     "不是投递；生产节拍若走这条路，等于每轮什么都没做" % _shadow)
        print("UNJUDGEABLE: 基线之后**没有**真投调度事件行（0 行）⇒ 不可判 ⇒ rc=2"
              "（不是绿：还没有修后的投递样本，等下一轮调度再量）%s" % _hint, file=sys.stderr)
        return 2
    allow = {x.strip() for x in (getattr(a, "dup_allow", "") or "").split(",") if x.strip()}
    per = {}
    for tid, sha, r in rows:
        per.setdefault(tid, []).append(sha)
    over = []
    for tid, shas in per.items():
        if tid in allow:
            continue
        if len(shas) > 1:
            over.append((tid, len(shas), len(set(shas))))
    # ★ 2026-12-05 00:0x（陈方思 chat-20261204-233037 §四）：把"三种看不见"的判读法**印在表头**，
    #   而不是留在回执里。谁看尺子都能一眼分清"没跑"和"跑了但没投"，不必回头问人。
    print("【三格·读法】影子=send_args.no_deliver=true（不投不记账，须响亮失败）"
          "｜未投达=state∈{not_acked,no_deliver,cannot_start,stubbed}（会重投）"
          "｜没跑=连 [sched-event][diag] HIT= 那行都不出现")
    print("【三格】域 = 真投调度事件 %d 行 / %d 个对象（剔除影子行后%s）"
          "｜另：影子行 %d 条（不投不记账，不算投递）"
          % (len(rows), len(per), ("；基线之后" if _bts else ""), _shadow))
    print("【三格】坏项 = %d 个对象投递倍数 >1（允许白名单 %s）"
          % (len(over), sorted(allow) or "无"))
    for tid, n, uniq in sorted(over, key=lambda x: -x[1])[:5]:
        print("         · %s：投 %d 次 / 唯一正文 %d 种" % (tid, n, uniq))
    ratio = (float(len(rows)) / len(per)) if per else 0.0
    print("【三格】结论 = 行/对象 = %.2f（==1 才算正常）｜rc=%d" % (ratio, 1 if over else 0))
    return 1 if over else 0


def main():
    ap = _UP()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--reap", action="store_true",
                    help="回收 lease 过期的预约（写 abandoned 并 attempt_epoch+1）；--dry-run 只报不改")
    ap.add_argument("--enqueue", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--oneline", action="store_true")
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--enqueue-from-triage", action="store_true")
    ap.add_argument("--adjudicate", action="store_true")
    ap.add_argument("--receipts", action="store_true")
    ap.add_argument("--wakes", action="store_true")
    # TSK-DEL-0919：投递倍数尺子（CTO 2026-12-04 口径：总行数/唯一对象数 == 1）
    ap.add_argument("--dup-ratio", action="store_true",
                    help="判据：真投调度事件 行数/唯一对象数 必须 ==1（>1 判红，白名单见 --dup-allow）")
    ap.add_argument("--dup-file", default=None, help="缺省 data/dispatch/chats.jsonl")
    ap.add_argument("--dup-allow", default="", help="逗号分隔的例外 task_id（确有真实重复事件）")
    ap.add_argument("--dup-baseline", metavar="ISO", help="基线时刻（只判它之后的投递；默认读 data/dispatch/sched-dedupe-baseline.json）")
    ap.add_argument("--dup-baseline-file", help="基线件路径（默认真源件）")
    ap.add_argument("--dup-since", default=None, help="只统计 ts >= 该时刻（ISO 串比较，用于「修后必须 ==1」）")
    # D-1（TSK-GRV-0354）判据：每条 ev=delivered 必须有真实投递证据（chats.jsonl 的
    # delivered_real=true 或 acked），否则 rc=1 判红。零副作用（只读两份台账）。
    ap.add_argument("--delivery-audit", action="store_true",
                    help="判据：ev=delivered 必须有 chats.jsonl 里的真投/acked 证据，否则 rc=1")
    # TSK-GRV-0359：作用域。默认只对 D-1 修复后的新增行判红，历史欠账进 legacy 只报不计红。
    ap.add_argument("--audit-since", default=None,
                    help="只对 ts >= 该时刻的 delivered 判红（缺省取 D-1 修复时刻 %s）" % DEADLETTER_CUTOFF)
    ap.add_argument("--audit-tail", type=int, default=0,
                    help="只看最后 N 条 delivered（0=不限）")
    ap.add_argument("--audit-all", action="store_true",
                    help="回到全量扫描：历史欠账也算红（默认关）")
    # D-1：本次轮询的投递口径。direct=真投（会打断对方一轮）；defer=进摘要队列（默认，与旧行为一致，
    #      但**不再冒充已投**：队列事件写 ev=deferred + delivered_real=false）。
    ap.add_argument("--delivery", choices=["direct", "defer"], default=None,
                    help="本次 --once 的投递口径（等价 DISPATCH_DELIVERY 环境变量）；"
                         "缺省 direct（实时派单必须能立刻叫醒人），defer 只作显式降级")
    # ★★★ 2026-12-01T11:1x（总裁：「关单不就是 TASK 调度的一个子功能么，为何还要单独搞一个机制」）
    #   他说对了：调度器原有阶段链 = enqueue-from-triage → once → wakes → audit，
    #   **整条链里没有任何一步会判断/推进"能不能关单"**（closure-ready-sweep.py 头注释也写着这句）。
    #   所以我先前另做了一个 close-mech.py + 独立 timer —— 那是补丁，不是结构。
    #   现在把 close 作为**调度器的一个阶段**接进来（单一入口，谓词仍只有一份实现：close-mech）。
    ap.add_argument("--close", action="store_true", help="关单阶段：判 C1–C6、机械指派第二席核验、催证据")
    ap.add_argument("--close-batch", type=int, default=20, help="--close 时每席本轮最多派几张（默认 20）")
    ap.add_argument("--close-dry-run", action="store_true")
    ap.add_argument("--schedule", action="store_true", help="登记周期任务（配 --task/--seat/--every）")
    ap.add_argument("--unschedule", action="store_true")
    ap.add_argument("--open", action="store_true", help="看周期登记表 + timer 存活（timer 死 ⇒ rc=1）")
    ap.add_argument("--every", type=int, default=0, help="周期秒数（>=60）")
    ap.add_argument("--recheck-cmd", dest="recheck_cmd", default="",
                    help="复核命令（--schedule 必填：缺失 ⇒ rc=2 拒绝写登记表，TSK-DEL-0441 AC-3）")
    ap.add_argument("--paused", action="store_true",
                    help="登记为暂停态（enabled=false）：登记表真实存在、可重建、可判 timer，但零派单")
    ap.add_argument("--nudge", action="store_true", help="对已投未醒的 task 再叫一次")
    ap.add_argument("--record-direct", action="store_true",
                    help="TSK-DEL-0441 T4：登记一条不经队列的直发（--task + --session/--seat），"
                         "使其进入 --wakes 接单确认；登记 ≠ 接单")
    ap.add_argument("--autopick", action="store_true", help="从台账自动挑可执行单入队")
    ap.add_argument("--limit", type=int, default=3, help="--autopick 单轮最多挑几条（默认 3）")
    ap.add_argument("--window", type=int, default=10,
                    help="接单确认窗口（分钟）：投递后该窗口内零新增对话事件 ⇒ 记「已投未醒」")
    ap.add_argument("--strict", action="store_true",
                    help="严格模式：无法判定的条目也计入失败（rc=1），避免'读不到就当我没看见'")
    ap.add_argument("--as", dest="verdict", choices=list(ADJ_VALUES))
    ap.add_argument("--by", default="VP")
    ap.add_argument("--give-up", action="store_true",
                    help="人工放弃一条单（TSK-DEL-0570 ④）：写 abandoned 终态、出告警、历史保留，需 --reason")
    ap.add_argument("--reason", default="", help="--give-up 的放弃理由（必填）")
    ap.add_argument("--task"); ap.add_argument("--seat"); ap.add_argument("--session")
    ap.add_argument("--spec-hash", default=None); ap.add_argument("--note", default="")
    ap.add_argument("--require-spec-hash", action="store_true",
                    help="工作路径专用：未带 --spec-hash ⇒ rc=12 fail-closed（返工/重派必须换 spec_hash）")
    # STEP0（TSK-GRV-0358）：调度事件收件人从 config/dispatch/scheduler.json 读；
    # 这两个入口只做「看当下会投给谁」与「发一条」，收件人都不写死。
    ap.add_argument("--sched-route", action="store_true",
                    help="只读：打印本工具当下把调度事件投给谁（JSON；rc≠0 = 登记表不可用，fail-closed）")
    ap.add_argument("--sched-event", action="store_true",
                    help="把一条调度事件投给 active_scheduler（配 --task；--dry-run 只打印 argv）")

    a = ap.parse_args()
    # D-1：--delivery 只是给 DISPATCH_DELIVERY 一个显式入口（deliver() 每轮读 env，
    #      跟 systemd timer 不传参的老路径等价）。direct ⇒ 真投，defer ⇒ 进摘要队列但如实标注。
    if getattr(a, "delivery", None):
        os.environ["DISPATCH_DELIVERY"] = a.delivery
    # ★ 关单阶段（调度器的一个子功能；总裁 2026-12-01T11:1x 的指正）
    #   谓词只有一份实现：tools/close-mech.py（它 import task-update.closure_check）
    #   这里只做"阶段接续"，不复制任何判据。
    if a.close:
        import subprocess as _sp
        _cmd = [sys.executable, os.path.join(BASE, "tools", "close-mech.py"),
                "--batch", str(a.close_batch)]
        if not a.close_dry_run:
            _cmd.append("--apply")
        _r = _sp.run(_cmd, capture_output=True, text=True, timeout=900)
        sys.stdout.write(_r.stdout)
        if _r.returncode != 0:
            sys.stderr.write(_r.stderr)
            return _r.returncode
        return 0
    if a.enqueue:
        if not a.task:
            print("--enqueue 需要 --task", file=sys.stderr); return 2
        # TSK-DEL-0570 ③：台账门禁——台账已知且 status != open 的单，不许进派单队列
        # （VP：「台账里状态不是 open 的，派单器不该把它当可派」。非台账单放行，见上 helper。）
        _rst, _rnote = registry_task_status(a.task)
        if _rst is not None and _rst != "open":
            print("E_STATUS_NOT_OPEN: 台账 %s status=%s%s，非 open 单不进派单队列"
                  % (a.task, _rst, ("（ruling: %s）" % _rnote) if _rnote else ""), file=sys.stderr)
            print(f"[enqueue] 拒绝 {a.task}：台账状态非 open，队列未变", file=sys.stderr)
            return 13
        # TSK-DEL-0505/0441：席位 → 完整 session_id（VP 不必手抄 sid）
        sid, err = resolve_session(a.session, a.seat)
        if err:
            print(err, file=sys.stderr)
            print(f"[enqueue] 拒绝 {a.task} → {a.seat or a.session}：目标无法解析（rc=10），队列未变",
                  file=sys.stderr)
            return 10
        # TSK-DEL-0457 AC1/AC2：入队前校验目标会话存在性，不存在 ⇒ rc≠0 且**不落队列**
        bad = target_unresolved(sid)
        if bad:
            print(bad, file=sys.stderr)
            print(f"[enqueue] 拒绝 {a.task} → {sid}：目标会话不可投递（rc=10），队列未变", file=sys.stderr)
            return 10
        # rc=12：工作路径必须带 spec_hash（fail-closed）。理由：无 spec_hash 时指纹折成 "-"，
        # 历史 delivered 会把同一张卡永久挡住（实测生产 344/419 指纹已 delivered ⇒ 空转）。
        if a.require_spec_hash and not str(a.spec_hash or "").strip():
            print("E_SPEC_HASH_MISSING: --require-spec-hash 下必须给 --spec-hash "
                  "（形如 <flow>/<node>/v<visit>/e<epoch>）", file=sys.stderr)
            print(f"[enqueue] 拒绝 {a.task}：缺 spec_hash，队列未变", file=sys.stderr)
            return 12
        # TSK-DEL-0440 用例 3：同指纹未终结 ⇒ 拒绝重复入队
        dup = queued_duplicate(load_events(), a.task, sid, a.spec_hash)
        if dup:
            print("E_DUPLICATE_ENQUEUE: %s → %s 已存在未终结入队（status=%s，入队于 %s），拒绝重复"
                  % (a.task, sid, dup.get("status"), dup.get("enqueued_at")), file=sys.stderr)
            print(f"[enqueue] 拒绝 {a.task}：重复入队，队列未变", file=sys.stderr)
            return 3
        # 2026-11-25 DP：空正文会投出空壳派单（deliver 取 it['note']），空壳照样产生 ack
        # 凭据 ⇒ 污染判据③证据。放在席位/目标/去重校验之后：那些错误码必须先报（A3/A5/A6）。
        if not str(a.note or "").strip():
            print("E_NOTE_REQUIRED: enqueue 必须带 --note（派单正文），空正文会投出空壳派单", file=sys.stderr)
            print(f"[enqueue] 拒绝 {a.task}：缺派单正文，队列未变", file=sys.stderr)
            return 2
        # TSK-DEL-0584：--dry-run 在这里一直是**空转**的 —— 上面所有校验都做了，但没人看 a.dry_run，
        # 于是「只看会投什么」照样 append 一条 enqueue 事件；紧接着的真入队就被自己制造的
        # E_DUPLICATE_ENQUEUE 拒掉（实测：queue.jsonl mtime 变化 + 2 条 enqueue，再真入队被拒）。
        # 修法：校验全部跑完（dry-run 也要能报同样的错码，才有诊断价值），**只在写之前**刹车。
        # 不动 queued_duplicate：人工重复入队仍必须被拒（AC④）。
        # ★ STEP0（TSK-GRV-0358）：派单 = 一次调度事件 ⇒ **写之前**先证明收件人能从登记表定出来。
        #   定不出来（表缺失 / 无 active_scheduler / 不在编 / 解析不到会话 / 信道坏）⇒
        #   队列未变、rc≠0，**不回落到硬编码席位静默继续**。
        try:
            _route = scheduler_route()
        except SchedRouteError as e:
            print("❌ %s：%s" % (e.code, e.message), file=sys.stderr)
            print(f"[enqueue] 拒绝 {a.task}：调度器路由不可用（rc={e.rc}），队列未变", file=sys.stderr)
            return e.rc
        if a.dry_run:
            print(f"[enqueue]（dry-run）会写入 {a.task} → {a.seat or sid}（session={sid}）："
                  f"队列未变、事件未落盘；调度事件将投给 {_route['seat']}（{_route['source']}）")
            return 0
        _epoch = next_attempt_epoch(load_events(), a.task)
        append({"ev": "enqueue", "task_id": a.task, "target_seat": a.seat, "session_id": sid,
                "spec_hash": a.spec_hash, "note": a.note, "attempt_epoch": _epoch,
                "lease_until": iso_in(LEASE_SEC), "ts": now()})
        print(f"[enqueue] {a.task} → {a.seat or sid}（session={sid}）")
        try:
            emit_scheduler_event(a.task, trigger="dispatch-poll --enqueue", route=_route,
                                 target_seat=getattr(a, "seat", None))
        except SchedRouteError as e:
            print("❌ %s：%s" % (e.code, e.message), file=sys.stderr)
            print(f"[enqueue] {a.task} 已入队，但**调度事件没投出去**（rc={e.rc}）⇒ 派单不算完成",
                  file=sys.stderr)
            return e.rc
        return 0
    if a.give_up:
        # TSK-DEL-0570 ④/⑤d：人工放弃 = 显式终态，写进数据，出告警，历史保留。
        # 判据顺序：参数 → 在队 → 已放弃（幂等）→ 已投/已完成（拒绝）→ 落 abandoned。
        if not a.task:
            print("--give-up 需要 --task", file=sys.stderr); return 2
        if not str(a.reason or "").strip():
            print("--give-up 需要 --reason（放弃必须留原因，空原因等于没放弃）", file=sys.stderr); return 2
        events = load_events()
        items = fold(events)
        it = items.get(a.task)
        if it is None:
            print("E_NOT_IN_QUEUE: %s 不在派单队列（从未入队）" % a.task, file=sys.stderr)
            return 3
        evs = [e for e in events if e.get("task_id") == a.task]
        if evs and evs[-1].get("ev") == "abandoned":
            print("[give-up] %s 末事件已是 abandoned，幂等 no-op" % a.task)
            return 0
        if it["status"] in ("delivered", "completed", "cancelled"):
            print("E_ALREADY_TERMINAL: %s status=%s，已投/已完成/已取消的单不许标「放弃」" % (a.task, it["status"]),
                  file=sys.stderr)
            return 3
        append({"ev": "abandoned", "task_id": a.task, "attempts": it["attempts"],
                "last_error": "人工放弃：%s" % str(a.reason).strip(),
                "session_id": it.get("session_id"), "target_seat": it.get("target_seat"), "ts": now()})
        print("[give-up] %s → abandoned（%s），不再进告警，历史保留" % (a.task, str(a.reason).strip()))
        return 0
    if a.schedule:
        if not a.task:
            print("--schedule 需要 --task", file=sys.stderr); return 2
        if not a.every:
            print("--schedule 需要 --every <秒>（周期）", file=sys.stderr); return 2
        # TSK-DEL-0441 AC-3：--schedule 必须带 --recheck-cmd —— 没有复核命令的周期任务
        # 永远无法被复核（到期即静默），拒绝写入登记表，rc=2。
        if not (a.recheck_cmd or "").strip():
            print("E_RECHECK_CMD_REQUIRED: --schedule 必须带 --recheck-cmd <cmd> ——"
                  " 无复核命令的周期任务无法被复核，拒绝写入登记表（TSK-DEL-0441 AC-3）",
                  file=sys.stderr)
            return 2
        return schedule_add(a.task, a.seat, a.session, a.every, a.note or "",
                            paused=bool(getattr(a, "paused", False)),
                            recheck_cmd=a.recheck_cmd.strip())
    if a.unschedule:
        if not a.task:
            print("--unschedule 需要 --task", file=sys.stderr); return 2
        return schedule_remove(a.task)
    if a.open:
        return schedule_open()
    if a.autopick:
        return autopick(a.limit, a.dry_run)
    if a.nudge:
        if not a.task:
            print("--nudge 需要 --task", file=sys.stderr); return 2
        return nudge(a.task, a.seat, a.session, a.note or "")
    if a.record_direct:
        if not a.task:
            print("--record-direct 需要 --task", file=sys.stderr); return 2
        if not a.session and not a.seat:
            print("E_TARGET_UNRESOLVED: --record-direct 需要 --session 或 --seat"
                  "（直发必须有明确目标会话，fail-closed）", file=sys.stderr)
            return 2
        return record_direct(a.task, a.seat, a.session, a.note or "")
    if a.dup_ratio:
        return cmd_dup_ratio(a)
    if a.wakes:
        return verify_wakes(a.window, strict=a.strict)
    if a.delivery_audit:
        return delivery_audit(since=a.audit_since, tail=a.audit_tail, all_rows=a.audit_all)
    if a.receipts:
        return receipts()
    if a.adjudicate:
        if not a.task or not a.verdict:
            print("--adjudicate 需要 --task 与 --as dispatch|hold|close|reject", file=sys.stderr); return 2
        return adjudicate(a.task, a.verdict, a.note or "", a.by)
    if a.enqueue_from_triage:
        return enqueue_from_triage(a.dry_run)
    if a.audit:
        n = audit()
        if n and not a.dry_run:
            print("[notify]", notify_vp(f"机制自证：triage pending 有 {n} 条未入队（VP 尚未按机制调度）"))
        return 0 if n == 0 else 1
    if a.status:
        ev = load_events(); items = fold(ev)
        if a.oneline:
            oneline(items, ev); return 0
        return 0 if status(items, ev) == 0 else 0
    if a.reap:
        done = reap(load_events(), dry_run=a.dry_run)
        for e in done:
            print("[reap] %s epoch=%s ⇒ abandoned（%s），下一 epoch=%s"
                  % (e["task_id"], e["attempt_epoch"], e["reap_reason"], e["next_attempt_epoch"]))
        print("[reap] 回收 %d 条%s" % (len(done), "（dry-run 未落盘）" if a.dry_run else ""))
        return 0

    if a.once:
        rc = once(a.dry_run)
        # S0-5b 心跳：把「轮询真的跑过一轮 + 结果如何」落盘，供 s0-5b-watchdog.py 判停摆。
        # 注意方向：这里只管**记节拍**，判停摆由另一个进程做（自己判自己=橡皮章）。
        if not a.dry_run:
            beat(rc)
        if rc != 0 and not a.dry_run:
            items = fold(load_events())
            bad = [i for i in items.values() if i["status"] in ("failed", "dead_target")]
            q = [i for i in items.values() if i["status"] == "queued"]
            summary = (f"队列应投 {len(q)} 条未动、失败/死目标 {len(bad)} 条"
                       + ("；最近：" + "、".join(f"{i['task_id']}({i['last_error']})" for i in bad[:3]) if bad else ""))
            print("[notify]", notify_vp(summary))
        return rc
    if a.sched_route:
        try:
            rt = scheduler_route()
        except SchedRouteError as e:
            print(json.dumps({"ok": False, "rc": e.rc, "code": e.code, "message": e.message,
                              "cfg": SCHEDULER_CFG, "roster": ROSTER}, ensure_ascii=False))
            return e.rc
        print(json.dumps(dict(rt, ok=True, rc=0, roster=ROSTER), ensure_ascii=False))
        return 0
    if a.sched_event:
        if not a.task:
            print("--sched-event 需要 --task（调度事件必须指名调哪张单）", file=sys.stderr)
            return 64
        try:
            code = emit_scheduler_event(a.task, trigger=a.note or "manual --sched-event",
                                        dry_run=a.dry_run)
        except SchedRouteError as e:
            print("❌ %s：%s" % (e.code, e.message), file=sys.stderr)
            return e.rc
        return 0 if code in (0, 2) else 1
    ap.print_help(); return 2


HEARTBEAT = os.environ.get("DISPATCH_HEARTBEAT") or os.path.join(BASE, "data/dispatch/heartbeat.jsonl")


def beat(rc):
    """记一次节拍（append-only）。落盘失败不许影响轮询本身，但要在 stderr 说出来。"""
    try:
        os.makedirs(os.path.dirname(HEARTBEAT), exist_ok=True)
        with open(HEARTBEAT, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": datetime.now().astimezone().isoformat(),
                                "rc": rc, "by": "dispatch-poll --once"}, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[heartbeat] 落盘失败: {type(e).__name__}: {e}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
