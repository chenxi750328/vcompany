#!/usr/bin/env python3
"""调度器指定表：谁是调度器（可配置），调度事件发给它触发调度。

背景（STEP0 硬需求）：调度逻辑原来散在 tools/dispatch-poll.py（15 分钟轮询 + 队列）
/tools/run-layer.py / tools/sched-scope.py，**没有任何「指定谁是调度器」的配置**，
等于把某个席位（陈小九-CTO）硬编码在 timer 的登记行里。本工具补这一格：

  config/dispatch/scheduler.json    ← 「谁是调度器」的唯一真源（本工具是唯一合法写入口）
  data/dispatch/scheduler-changes.jsonl ← 换人留痕（append-only，含 old/new/backup/by/reason）

三条子命令：

  --show                        打印当前调度器 + 是否在编制表（config/dispatch/roster.json）内
                                + 该 AG 的会话是否可解析（seat-send --resolve，退化为 roster.session_id）
                                rc=0 健康；rc=1 漂移（表缺失 / 无 active_scheduler / 不在编制表 / 会话不可解析）
  --set <ag_or_seat> --by <who> --reason <why>
                                换调度器：先备份再写，再追加一行留痕
                                rc=0 成功｜rc=3 目标不在编制表内（拒改）｜rc=4 --by 不是总裁/VP（拒改）
                                rc=5 目标有歧义或会话不可解析｜rc=6 与当前相同（无变化，不落台账）
  --emit-event --task <TSK> [--dry-run]
                                把一次「调度事件」发给 active_scheduler 指定的 AG
                                真发：python3 tools/ag-chat.py send --to <seat> --delivery <cfg> --task <TSK> --text <模板>
                                **必须显式带 --delivery**（ag-chat 不给就是 rc=14 E_DELIVERY_REQUIRED）
                                --dry-run：只打印将要执行的 argv 与正文，不调 ag-chat、不落 chats.jsonl

红线：换调度器不是执行层能自定的 ⇒ --by 只认总裁/VP（rc=4）；目标必须在编制表内（rc=3）。
任何会话不得手写 scheduler.json（手改不落 changes 台账 = 不可追溯）。

测试注入（全部可选，测试件用）：SCHEDULER_CFG / SCHEDULER_ROSTER / SCHEDULER_CLONES /
SCHEDULER_CHANGES / SCHEDULER_SEAT_SEND / SCHEDULER_AGCHAT / SCHEDULER_SESSIONS。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CFG = os.environ.get("SCHEDULER_CFG") or os.path.join(ROOT, "config", "dispatch", "scheduler.json")
ROSTER = os.environ.get("SCHEDULER_ROSTER") or os.path.join(ROOT, "config", "dispatch", "roster.json")
CLONES = os.environ.get("SCHEDULER_CLONES") or os.path.join(ROOT, "config", "agnet", "clones.json")
CHANGES = os.environ.get("SCHEDULER_CHANGES") or os.path.join(ROOT, "data", "dispatch", "scheduler-changes.jsonl")
SEAT_SEND = os.environ.get("SCHEDULER_SEAT_SEND") or os.path.join(ROOT, "tools", "seat-send.py")
AGCHAT = os.environ.get("SCHEDULER_AGCHAT") or os.path.join(ROOT, "tools", "ag-chat.py")
SESSIONS = os.environ.get("SCHEDULER_SESSIONS") or "/home/cx/.dsh-02/sessions/--home-cx-dptest--"

# --by 白名单：总裁 / 副总裁 / VP（含 "陈小九-VP" 这种席位写法）。
# 显式不认：dispatch-bot / scheduler / CTO / 执行层任何席（换调度器不是执行层能自定的）。
BY_ALLOWED = re.compile(r"总裁|副总裁|president|ceo|(?<![a-z])vp(?![a-z])", re.IGNORECASE)

RC = {"ok": 0, "drift": 1, "not_in_roster": 3, "by_not_allowed": 4, "ambiguous": 5,
      "no_change": 6, "no_scheduler": 7, "no_delivery": 14, "usage": 64}


def ts():
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def jload(path, required=False):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        if required:
            raise SystemExit("E_MISSING_CFG: 找不到 %s（先用 tools/scheduler-designate.py --set 建档）" % path)
        return None
    except Exception as e:  # noqa: BLE001
        if required:
            raise SystemExit("E_BAD_CFG: %s 解析失败：%s" % (path, e))
        return None


def jdump_atomic(path, obj):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".scheduler.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def roster_entries():
    d = jload(ROSTER) or {}
    return [a for a in (d.get("ags") or []) if isinstance(a, dict) and a.get("id")]


def clone_entries():
    d = jload(CLONES) or {}
    items = d.get("clones") if isinstance(d, dict) else d
    return [c for c in (items or []) if isinstance(c, dict)]


class Fail(Exception):
    def __init__(self, rc, code, message, extra=None):
        super().__init__(message)
        self.rc, self.code, self.message, self.extra = rc, code, message, extra or {}


# ─────────────── 目标解析：ag_id / 姓名 / dsh_title / session_id → 可投递席位 ───────────────
def _clone_seat(c):
    return c.get("dsh_title") or c.get("seat") or c.get("clone_id")


def _pick_clone(entry, title_hint=None):
    """编制表一条 → 具体分身（决定 /--to 用哪个可路由席位名）。多分身时按确定性顺序挑。"""
    seat_id = entry["id"]
    cands = [c for c in clone_entries()
             if seat_id in (c.get("seat"), c.get("instance_of"), c.get("clone_id"))]
    if not cands:
        return None
    if title_hint:
        for c in cands:
            if title_hint in (c.get("dsh_title"), c.get("clone_id")):
                return c
    sid = entry.get("session_id")
    if sid:
        for c in cands:
            if c.get("sid_current") == sid:
                return c
    defaults = [c for c in cands if c.get("status") == "active_default"]
    if len(defaults) == 1:
        return defaults[0]
    if len(cands) == 1:
        return cands[0]
    return None


def resolve_target(target):
    """返回 {ag, seat, clone_id, session_id, via}；失败抛 Fail(rc=3 不在编制表 / rc=5 歧义)。"""
    t = str(target).strip()
    if not t:
        raise Fail(RC["not_in_roster"], "E_EMPTY_TARGET", "目标为空")

    entries = roster_entries()
    entry, hint = None, None
    for key in ("id", "name", "session_id", "seat"):
        hits = [e for e in entries if str(e.get(key) or "") == t]
        if len(hits) == 1:
            entry = hits[0]
            break
        if len(hits) > 1:
            raise Fail(RC["ambiguous"], "E_AMBIGUOUS_TARGET",
                       "「%s」在编制表里命中 %d 条（%s），请用 ag_id 或 dsh_title 指定"
                       % (t, len(hits), ", ".join(e["id"] for e in hits)),
                       {"candidates": [e["id"] for e in hits]})

    if entry is None:
        # 编制表没有 → 只认 clones.json 的 dsh_title/clone_id（陈小九-CTO 这类席位写法）
        chits = [c for c in clone_entries() if t in (c.get("dsh_title"), c.get("clone_id"))]
        if not chits:
            raise Fail(RC["not_in_roster"], "E_NOT_IN_ROSTER",
                       "「%s」不在编制表 %s 内 ⇒ 拒改（先把该 AG 登记进编制表）" % (t, ROSTER))
        if len(chits) > 1:
            raise Fail(RC["ambiguous"], "E_AMBIGUOUS_TARGET",
                       "「%s」在 clones.json 命中 %d 个分身（%s），请用 dsh_title 指定"
                       % (t, len(chits), ", ".join(str(c.get("clone_id")) for c in chits)))
        hint = chits[0]
        ag = hint.get("instance_of") or hint.get("seat")
        entry = next((e for e in entries if e["id"] == ag), None)
        if entry is None:                      # 分身存在但 AG 不在编制表 ⇒ 同样拒（red line）
            raise Fail(RC["not_in_roster"], "E_NOT_IN_ROSTER",
                       "「%s」解析到 ag=%s，但该 AG 不在编制表 %s 内 ⇒ 拒改" % (t, ag, ROSTER))

    clone = hint if hint and hint.get("dsh_title") == t else _pick_clone(entry, title_hint=t)
    if clone is None and hint is not None:
        clone = hint
    seat = _clone_seat(clone) if clone else (entry.get("name") or entry["id"])
    sid = (clone or {}).get("sid_current") or entry.get("session_id")
    out = {
        "ag": entry["id"],
        "seat": seat,
        "clone_id": (clone or {}).get("clone_id"),
        "session_id": sid,
        "via": "clones" if hint else "roster",
    }
    if not sid:
        raise Fail(RC["ambiguous"], "E_NO_SESSION",
                   "「%s」在编制表内，但没有任何会话 id 可解析（status=%s）"
                   % (t, entry.get("status")), {"entry": entry})
    return out


# ─────────────── 会话可解析性（调度事件投得出去吗） ───────────────
def resolve_session(seat, session_id=None):
    """席名 → 会话。先问 seat-send（含分身歧义判定），退化到 roster.session_id + 会话目录存在性。"""
    info = {"resolvable": False, "via": None, "sid": None, "clone_id": None, "err": None}
    if os.path.exists(SEAT_SEND):
        try:
            r = subprocess.run([sys.executable, SEAT_SEND, "--resolve", str(seat)],
                               capture_output=True, text=True, timeout=60)
            line = ""
            for ln in reversed((r.stdout or "").strip().splitlines()):
                if ln.strip().startswith("{"):
                    line = ln.strip()
                    break
            if line:
                j = json.loads(line)
                if j.get("ok") and j.get("sid"):
                    info.update(resolvable=True, via="seat-send", sid=j.get("sid"),
                                clone_id=j.get("clone_id"), legacy_bare_name=bool(j.get("legacy_bare_name")))
                    return info
                info["err"] = j.get("error") or "seat-send 未解析出会话"
        except Exception as e:  # noqa: BLE001
            info["err"] = "seat-send 异常：%s" % e
    if session_id and os.path.isdir(os.path.join(SESSIONS, session_id)):
        info.update(resolvable=True, via="roster+session_dir", sid=session_id,
                    err=None if not info["err"] else info["err"])
        return info
    if session_id and not info["err"]:
        info["err"] = "会话目录不存在：%s" % os.path.join(SESSIONS, session_id)
    return info


# ─────────────── --show ───────────────
def cmd_show(a):
    cfg = jload(CFG)
    report = {"cfg": CFG, "roster": ROSTER, "changes": CHANGES,
              "exists": cfg is not None, "active_scheduler": None,
              "in_roster": False, "session": {"resolvable": False}, "ok": False, "problems": []}
    if not cfg:
        report["problems"].append("E_NO_CFG：%s 不存在" % CFG)
    else:
        act = cfg.get("active_scheduler")
        report["active_scheduler"] = act
        if not act:
            report["problems"].append("E_NO_ACTIVE：active_scheduler 为空（没人负责调度）")
        else:
            ag = act.get("ag")
            entry = next((e for e in roster_entries() if e["id"] == ag), None)
            report["in_roster"] = entry is not None
            if entry is None:
                report["problems"].append("E_NOT_IN_ROSTER：%s 不在编制表 %s 内（调度事件将投给一个不该接单的席）"
                                          % (ag, ROSTER))
            else:
                report["roster_entry"] = {"id": entry["id"], "name": entry.get("name"),
                                          "seat": entry.get("seat"), "status": entry.get("status"),
                                          "session_id": entry.get("session_id")}
                if str(entry.get("status") or "").startswith("standby"):
                    report["problems"].append("E_STANDBY：该席 status=%s（编制表标注派发不可用）"
                                              % entry.get("status"))
            sess = resolve_session(act.get("seat") or ag, act.get("session_id") or (entry or {}).get("session_id"))
            report["session"] = sess
            if not sess["resolvable"]:
                report["problems"].append("E_SESSION_UNRESOLVED：%s 的会话解析不到（%s）"
                                          % (act.get("seat") or ag, sess.get("err")))
            if act.get("session_id") and sess.get("sid") and act["session_id"] != sess["sid"]:
                report["problems"].append("W_SID_DRIFT：scheduler.json 记的 session_id=%s，实际解析=%s（会话被重建过，建议重新 --set 对齐）"
                                          % (act["session_id"], sess["sid"]))
            report["event_channel"] = (cfg.get("event_channel") or {})
            report["note"] = cfg.get("note")
    report["ok"] = not report["problems"]
    report["rc"] = 0 if report["ok"] else 1

    if a.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return report["rc"]

    print("scheduler-designate --show")
    print("  配置文件      : %s%s" % (CFG, "" if report["exists"] else "（不存在）"))
    act = report["active_scheduler"]
    if not act:
        print("  当前调度器    : （空 —— 没有指定任何人负责调度）")
    else:
        print("  当前调度器    : %s（ag=%s）" % (act.get("seat") or "?", act.get("ag")))
        print("  clone / sid   : %s / %s" % (act.get("clone_id") or "-", act.get("session_id") or "-"))
        print("  since         : %s" % (act.get("since") or "-"))
        print("  by            : %s" % (act.get("by") or "-"))
        if act.get("reason"):
            print("  reason        : %s" % act.get("reason"))
        if report["in_roster"]:
            e = report["roster_entry"]
            print("  在编制表内    : ✅ YES（%s：name=%s seat=%s status=%s）"
                  % (os.path.basename(ROSTER), e["name"], e["seat"], e["status"]))
        else:
            print("  在编制表内    : ❌ NO（%s 里没有 ag=%s ⇒ 调度事件发给了一个不该接单的席）"
                  % (os.path.basename(ROSTER), act.get("ag")))
        s = report["session"]
        if s["resolvable"]:
            print("  会话可解析    : ✅ YES（via=%s sid=%s%s）"
                  % (s.get("via"), s.get("sid"),
                     "，⚠️ 裸名解析(legacy)" if s.get("legacy_bare_name") else ""))
        else:
            print("  会话可解析    : ❌ NO（%s）" % s.get("err"))
        ec = report.get("event_channel") or {}
        print("  事件信道      : %s / delivery=%s"
              % (ec.get("kind") or "-", ec.get("delivery") or "-"))
        print("  note          : %s" % (report.get("note") or "-"))
    for p in report["problems"]:
        print("  ⚠️ %s" % p)
    print("  结论          : %s" % ("✅ 可调度（rc=0）" if report["ok"] else "❌ 漂移（rc=1）"))
    return report["rc"]


# ─────────────── --set ───────────────
def cmd_set(a):
    by = (a.by or "").strip()
    if not BY_ALLOWED.search(by):
        raise Fail(RC["by_not_allowed"], "E_BY_NOT_ALLOWED",
                   "拒改：--by「%s」不是总裁/VP。换调度器不是执行层能自定的（红线）" % by)
    new = resolve_target(a.set)
    cfg = jload(CFG, required=True)
    old = cfg.get("active_scheduler")
    stamp = ts()
    new = dict(new, since=stamp, by=by, reason=(a.reason or "").strip())
    if old and all(old.get(k) == new.get(k) for k in ("ag", "seat", "session_id")):
        print("无变化：当前调度器已经是 %s（ag=%s），未写文件、未落台账" % (new["seat"], new["ag"]))
        return RC["no_change"]

    backup = None
    if os.path.exists(CFG):
        bdir = os.path.dirname(os.path.abspath(CFG))
        backup = "%s.bak-%s" % (CFG, datetime.now().strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(CFG, backup)
    cfg["active_scheduler"] = new
    cfg["updated_at"] = stamp
    jdump_atomic(CFG, cfg)

    rec = {"ts": stamp, "action": "set", "by": by, "reason": new["reason"],
           "old": old, "new": new, "backup": backup, "cfg": CFG, "rc": 0,
           "tool": "tools/scheduler-designate.py"}
    os.makedirs(os.path.dirname(CHANGES), exist_ok=True)
    with open(CHANGES, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print("✅ 调度器已更换")
    print("  旧 : %s" % ("（空）" if not old else "%s（ag=%s）" % (old.get("seat"), old.get("ag"))))
    print("  新 : %s（ag=%s, clone=%s, sid=%s）" % (new["seat"], new["ag"], new.get("clone_id"), new.get("session_id")))
    print("  by : %s ｜ reason: %s" % (by, new["reason"] or "-"))
    print("  备份: %s" % (backup or "-"))
    print("  留痕: %s（+1 行）" % CHANGES)
    info = resolve_session(new["seat"], new.get("session_id"))
    if not info["resolvable"]:
        print("  ⚠️ 该席会话当前解析不到（%s）⇒ 调度事件会投不出去" % info.get("err"))
    print("  下一步: python3 tools/scheduler-designate.py --show")
    return RC["ok"]


# ─────────────── --emit-event ───────────────
def build_event_text(task, sched, by):
    """调度事件正文模板。首行就要让接单方知道「要调度哪张单」。"""
    return "\n".join([
        "[调度事件] 任务=%s" % task,
        "",
        "要调度：%s" % task,
        "调度器：%s（ag=%s｜%s）" % (sched.get("seat") or "?", sched.get("ag") or "?",
                                   sched.get("session_id") or "无 sid"),
        "触发源：%s ｜ 生成于 %s" % (by, ts()),
        "信道：ag-chat / delivery=%s（本事件不需要回执，只要求把这张单推起来）" % sched.get("_delivery", "defer"),
        "",
        "请按 STEP0 口径处理这张单（要调度的就是上面这个 TASK，不是别的单）：",
        "① 读台账真值：grep -n '%s' data/task-registry.jsonl（状态 / owner / 验收标准 / 卡点）" % task,
        "② 起 run：python3 tools/run-layer.py start --ag <执行席> --task %s --text '<补派说明>'" % task,
        "③ 跟到终态：run-layer.py status <run_id> / result <run_id>；终态后必须 run_reap（僵尸=0）",
        "④ 本事件只负责把单推起来：不许改单口径、不许自签验收（第二席核验，§15）",
        "",
        "—— 由 tools/scheduler-designate.py --emit-event 生成；换调度器改 config/dispatch/scheduler.json",
    ])



_IDEM = None


def _idem():
    """复用 `tools/dispatch-poll.py` 的幂等件：键 / 正文指纹 / append-only 台账。

    ★ 为什么是 import 而不是抽共享件（CTO chat-20261204-191336 裁定方案 1）：
      「重复投递的本质是同一逻辑真源被复制」——抽件会变成两份台账或两次加锁。
      所以这里只 **引用**，不复制；台账仍只有 `data/dispatch/sched-event-delivered.jsonl` 一份。
    """
    global _IDEM
    if _IDEM is None:
        import importlib.util as _ilu
        path = os.path.join(ROOT, "tools", "dispatch-poll.py")
        spec = _ilu.spec_from_file_location("dp_idem_for_designate", path)
        mod = _ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _IDEM = mod
    return _IDEM


def build_argv(task, text, sched, delivery, by, agchat=None):
    """构造 ag-chat 调用。**--delivery 必须在这里显式出现**（缺它 ag-chat 直接 rc=14）。"""
    target = sched.get("seat") or sched.get("ag")
    return [sys.executable, agchat or AGCHAT, "send",
            "--to", str(target),
            "--delivery", str(delivery),
            "--by", str(by),
            "--task", str(task),
            "--text", text]


def cmd_emit(a):
    cfg = jload(CFG, required=True)
    sched = cfg.get("active_scheduler")
    if not sched:
        raise Fail(RC["no_scheduler"], "E_NO_ACTIVE", "active_scheduler 为空：没有指定调度器，事件发不出去")
    task = (a.task or "").strip()
    if not task:
        raise Fail(RC["usage"], "E_NO_TASK", "--emit-event 必须带 --task <TSK>：调度事件要指名调度哪张单")
    ec = cfg.get("event_channel") or {}
    delivery = ec.get("delivery")
    if delivery not in ("direct", "defer"):
        raise Fail(RC["no_delivery"], "E_DELIVERY_INVALID",
                   "event_channel.delivery=%r 不合法（只认 direct/defer）；不猜默认值，否则 ag-chat rc=14" % delivery)
    by = (a.emit_by or ec.get("sender_by") or "scheduler-designate").strip()
    # ★ 2026-12-05 02:3x：本件此前**完全没有幽灵单守卫** —— 台账里不存在的 id 也照投
    #   （实测 TSK-FT-SCHED 一天被投 15 封，调度器被叫醒去调度一张不存在的单，纯烧 token）。
    #   口径与 dispatch-poll 一致：dry-run 下只告警不拦（要能看模板），真投时拒绝。
    if os.environ.get("SCHED_EVENT_ALLOW_PHANTOM") != "1":
        _rst, _ = _idem().registry_task_status(task)
        if _rst is None and task not in _idem()._pseudo_ids():
            if a.dry_run:
                print("⚠️ %s 是幽灵单（台账里没有这个 id，也不在伪 id 白名单）：真投会被 E_TASK_PHANTOM 拒绝" % task,
                      file=sys.stderr)
            else:
                raise Fail(RC.get("phantom") or 1, "E_TASK_PHANTOM",
                           "台账里没有 %s：拒绝把「不存在的单」投给调度器"
                           "（夹具请设 SCHED_EVENT_ALLOW_PHANTOM=1；节拍类事件请登记进 "
                           "config/dispatch/sched-event-pseudo-ids.json）" % task)
    text = build_event_text(task, dict(sched, _delivery=delivery), by)
    argv = build_argv(task, text, sched, delivery, by, a.agchat)
    # 自证：argv 里没有 --delivery 就不准往下走（这是 2026-12-01 rc=14 事故的机械防线）
    if "--delivery" not in argv or argv[argv.index("--delivery") + 1] != delivery:
        raise Fail(RC["no_delivery"], "E_DELIVERY_REQUIRED",
                   "内部错误：构造出的 argv 没带 --delivery %s ⇒ 拒绝发送（ag-chat 会 rc=14）" % delivery)
    if os.environ.get("DSH_SESSION_ID") and sched.get("session_id") == os.environ.get("DSH_SESSION_ID"):
        print("⚠️ 本会话就是 active_scheduler（自己发给自己 ⇒ ag-chat rc=10，不投递）；换一个触发方执行，或用 --dry-run 看模板")

    if a.dry_run:
        print("DRY-RUN：只打印，不调用 ag-chat（不落 chats.jsonl、不唤醒任何人）")
        print("  target  : %s（ag=%s）" % (sched.get("seat"), sched.get("ag")))
        print("  delivery: %s" % delivery)
        print("  argv    : %s" % json.dumps(argv, ensure_ascii=False))
        print("  argv 是否含 --delivery: %s" % ("YES ✅" if "--delivery" in argv else "NO ❌"))
        print("  --- text ---")
        print(text)
        print("  --- /text ---")
        return RC["ok"]

    # ★ 2026-12-04（CTO chat-20261204-191336 授权方案 1）：**同一事件只投一次**。
    #   键 = task|收件席位|触发源|被派席位（不含 ts/轮次/pid）+ 正文指纹；发前查、发后记。
    #   正文真变（内容换过）⇒ 放行；同正文重投 ⇒ 跳过并打印「已投递，跳过」。
    _mod = _idem()
    _trigger = "scheduler-designate --emit-event"
    _target = sched.get("seat") or sched.get("ag")
    _key = _mod.sched_event_key(task, _target, _trigger)
    # ★ 2026-12-05 02:3x（本席自查 · 第 49 笔错账）：我一度以为"重复投递"的根因是
    #   这里少调了一次 sched_canon（正文含「生成于 <ts>」⇒ 指纹每轮都变）。**这个判断是错的**：
    #   sched_body_sha16() 内部第 1474 行已经 `sha256(sched_canon(text))` ⇒ 再包一层是空操作。
    #   写在这里是为了让下一个人别重走：改之前先读被调函数，别照变量名猜语义。
    #   （真正的嫌疑在记账分支：见 reports/sched-event-dedupe.log 里
    #     「名单与自报不符…按名单记投达」有 60+ 条，而台账 sched-event-delivered.jsonl 只有 5 行。）
    _sha = _mod.sched_body_sha16(text)
    if os.environ.get("SCHED_EVENT_FORCE") != "1":
        # 判重按 **(key, 正文指纹) 二元组**（与 dispatch-poll 同一口径；陈方思 chat-193330 修法 b）。
        _hit_same = _mod.sched_ledger_hit(_key, body_sha=_sha)
        if _hit_same:
            print("⏭ 已投递，跳过：%s（key=%s｜%s 投给 %s｜chat=%s｜rc=%s）"
                  % (task, _key, _hit_same.get("ts") or "-", _target,
                     _hit_same.get("chat_id") or "-", _hit_same.get("rc")))
            print("   （该事件这份正文已投过；强制重投：SCHED_EVENT_FORCE=1；正文真变会自动放行）")
            return RC["ok"]
        _hit_any = _mod.sched_ledger_hit(_key)
        if _hit_any:
            print("[sched-event] 同一事件的**正文变了**（old %s → new %s）⇒ 允许重投"
                  % (_hit_any.get("body_sha16"), _sha), file=sys.stderr)

    if not os.path.exists(argv[1]):
        raise Fail(1, "E_NO_AGCHAT", "找不到 %s（没有 ag-chat 就没法发调度事件）" % argv[1])
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        print("❌ ag-chat 超时（目标未在窗口内起 turn）")
        return 1
    out = (r.stdout or "").strip()
    info = {}
    for ln in reversed(out.splitlines()):
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                info = json.loads(ln)
                break
            except Exception:  # noqa: BLE001
                continue
    code = info.get("code", r.returncode)
    print("调度事件已发出：task=%s → %s（ag=%s）" % (task, sched.get("seat"), sched.get("ag")))
    print("  chat_id : %s" % (info.get("chat_id") or "-"))
    print("  state   : %s" % (info.get("state") or info.get("error") or "-"))
    print("  rc      : %s（0=已回 2=已接单在跑 3=对方没醒 4=起不来 10=发给自己）" % code)
    # 发后记：只有真投出去（0=已回 / 2=已接单）才落幂等台账；
    # rc=3（对方没醒）/10（发给自己）/4（起不来）**不记**，否则下次会被自己的空投挡住。
    try:
        _code_i = int(code)
    except (TypeError, ValueError):
        _code_i = -1
    # ★ 2026-12-04 20:1x（CTO 20:03 实测生产仍 8.33 倍）：记账口径改成「**看有没有 chat_id**」。
    #   原来只认 rc∈{0,2} ⇒ 生产里 rc=3（acked_other：信箱收到了、确认态是别的）每轮判"没投成"
    #   ⇒ 不落台账 ⇒ 每轮重投。未投达只有 rc=4（起不来）/ rc=10（发给自己）。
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
    _BAD_STATES = ("not_acked", "no_deliver", "cannot_start", "stubbed")   # 已知坏状态压过自报 delivered=True
    _delivered = (bool(info.get("chat_id"))
                  and _state not in _BAD_STATES
                  and (_state in _DELIVERED_STATES or _delivered_flag is True)       # ★ 准入名单：不在名单里（含缺失/新状态/桩）⇒ 不记
                  and _code_i not in (4, 10))
    _selfreport_conflict = (_delivered_flag is False and _state in _DELIVERED_STATES)
    if _selfreport_conflict and _state != "deferred":   # defer 是已知良性：只落台账，不打 stderr
        print("  [幂等] ⚠️ state=%s 在准入名单内但自报 delivered=False ⇒ 按名单记投达（台账已留 note）"
              % _state, file=sys.stderr)
    if _delivered_flag is True and _state in ("not_acked", "no_deliver", "cannot_start", "stubbed"):
        print("[幂等] ⚠️ 投达自报冲突：state=%s 但 delivered=True ⇒ 按 state 判未投达（宁重投不丢）" % _state,
              file=sys.stderr)
    if _delivered:
        _mod.sched_ledger_add(_key, task, _target, _trigger, None,
                               chat_id=info.get("chat_id"), rc=_code_i, body=text,
                               note=("in_allowlist_but_selfreport_false" if _selfreport_conflict else None))
        print("  [幂等] 投达记账（rc=%s｜chat=%s）⇒ 同正文下次跳过"
              % (code, info.get("chat_id")))
    else:
        print("  [幂等] 未投达（rc=%s｜chat=%s）⇒ 不落台账（下次仍会重试）"
              % (code, info.get("chat_id") or "-"))
    print("  台账    : data/dispatch/chats.jsonl（ag-chat 记账）")
    if r.stderr.strip():
        print("  stderr  : %s" % r.stderr.strip().splitlines()[-1])
    return int(code) if str(code).lstrip("-").isdigit() else 1


def main(argv=None):
    ap = _UP(description="调度器指定表：谁是调度器 + 调度事件发给它（STEP0）", allow_abbrev=False)
    ap.add_argument("--show", action="store_true", help="打印当前调度器 + 是否在编制表内 + 会话是否可解析")
    ap.add_argument("--set", metavar="AG_OR_SEAT", help="换调度器（需同时给 --by 总裁/VP 与 --reason）")
    ap.add_argument("--by", help="谁下的令（只认总裁/VP，否则 rc=4 拒改）")
    ap.add_argument("--reason", help="为什么换（写进留痕台账）")
    ap.add_argument("--emit-event", action="store_true", help="把一次调度事件发给 active_scheduler")
    ap.add_argument("--task", metavar="TSK", help="要调度的任务号（调度事件必须指名）")
    ap.add_argument("--dry-run", action="store_true", help="只打印 argv 与正文，不调 ag-chat")
    ap.add_argument("--emit-by", help="调度事件里的发件人标识（默认取 event_channel.sender_by）")
    ap.add_argument("--agchat", help="覆盖 ag-chat.py 路径（测试注入用）")
    ap.add_argument("--json", action="store_true", help="--show 输出 JSON")
    a = ap.parse_args(argv)

    try:
        if a.show:
            return cmd_show(a)
        if a.set:
            if not a.by or not a.reason:
                raise Fail(RC["usage"], "E_USAGE", "--set 必须同时给 --by <总裁/VP> 与 --reason <why>")
            return cmd_set(a)
        if a.emit_event:
            return cmd_emit(a)
        ap.print_help(sys.stderr)
        return RC["usage"]
    except Fail as e:
        print("❌ %s：%s" % (e.code, e.message))
        if e.extra:
            print("   %s" % json.dumps(e.extra, ensure_ascii=False))
        return e.rc


if __name__ == "__main__":
    sys.exit(main())
