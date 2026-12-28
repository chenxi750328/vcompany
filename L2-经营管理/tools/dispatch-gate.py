#!/usr/bin/env python3
"""dispatch-gate.py — 任务调度单生成器（三道闸，纯数据层，不投递）

来源：VP 2026-11-21 23:3x 复核意见（三条 amend 已落地，dispatch 一上线会一次投 66 条）。
本工具只做「该不该投、该投哪几条、几条被推迟」，投递仍走 dispatch-qos/session_send（本文件不碰网络）。

三道闸（VP 定，逐条可机判）
  ① 单周期上限 5 条（按 overdue 时长降序），其余只记 deferred（含条数与原因）
  ② 同一 task_id 24h 内不重复投（键 = task_id + '@' + date，记 data/dispatch/sent.jsonl）
  ③ 只投「能动的」：owner 会话 24h 内已被投过同类单且无回应 ⇒ 不投，记 blocked_on=waiting_response

过期口径（SLA）
  open > 48h ｜ pending > 48h ｜ blocked > 24h ｜ proposed > 72h
  （in_progress/verified/accepted 不在此列：在动或在等验收）

产物
  data/dispatch/outbox/<task_id>-<date>.json   调度单（模板见 VP 2026-11-21 23:3x）
  data/dispatch/sent.jsonl                     append-only 索引（一行一单，含 run_id）
  reports/dispatch-cycle-<ts>.json             本周期结果：selected / deferred / skipped 及原因

用法
  python3 tools/dispatch-gate.py --dry-run          # 只算不落盘（默认）
  python3 tools/dispatch-gate.py --commit           # 落盘（写 outbox + sent.jsonl + cycle）
  python3 tools/dispatch-gate.py --commit --limit 5 # 改本周期上限
  python3 tools/dispatch-gate.py --stats            # 复算：周期数/投放数/推迟数/重复率
"""
from __future__ import annotations

import collections
import datetime
import json
import os
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = "/home/cx/dptest"
REGISTRY = os.path.join(ROOT, "data", "task-registry.jsonl")
CLONES = os.path.join(ROOT, "config", "agnet", "clones.json")
DISPATCH_DIR = os.path.join(ROOT, "data", "dispatch")
OUTBOX = os.path.join(DISPATCH_DIR, "outbox")
SENT = os.path.join(DISPATCH_DIR, "sent.jsonl")
TRIAGE = os.path.join(DISPATCH_DIR, "triage.jsonl")
TRIAGE_OVERRIDE = os.path.join(DISPATCH_DIR, "triage-override.json")
SESSIONS = "/home/cx/.dsh-02/sessions/--home-cx-dptest--"
ROSTER = os.path.join(ROOT, "reports", "smartag-roster.json")

SLA_HOURS = {"open": 48, "pending": 48, "blocked": 24, "proposed": 72}
DEFAULT_LIMIT = 5
# 0410-A 影子模式（总裁 2026-11-22T01:18:56 批 P0 影子 7 天）：只记判定，不投递。
# 规则表版本串进每条影子日志，7 天后能复算"当时用的是哪套闸门"。
SHADOW_RULES_VERSION = ("dispatch-gate/v1;gates=1-7;sla=open48/pending48/blocked24/proposed72;"
                        "stale_days=14;blocked_triage_days=7;dedupe_h=24;nocat=DEC")
SHADOW_LOG = os.path.join(ROOT, "data", "dispatch", "shadow.jsonl")
DEDUPE_HOURS = 24
WAITING_HOURS = 24  # ③ owner 会话被投过但未回应的观察窗
STALE_DAYS = 14     # ④ 超过 14 天不动：不投递，进 triage 桶等 VP 逐条裁定
BLOCKED_TRIAGE_DAYS = 7  # ⑦ blocked 超过 7 天：先问"这条 blocked 还成立吗"，不直接投
# 闸⑤：裁决类不投 owner —— 它们等的是总裁签字，不是 owner 干活；已在总裁台上，投递只会变噪音
NO_DISPATCH_CATEGORIES = {"DEC"}
TERMINAL = {"closed", "done", "canceled", "cancelled", "ruled", "rejected", "stale"}


def now() -> datetime.datetime:
    return datetime.datetime.now().astimezone()


def parse_ts(s):
    s = str(s or "").strip()
    if not s:
        return None
    try:
        d = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None
    return d if d.tzinfo else d.replace(tzinfo=now().tzinfo)


def load_registry():
    last = {}
    for line in open(REGISTRY, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        tid = r.get("id") or r.get("task_id")
        if tid:
            last[tid] = r
    return last


def load_clone_sessions():
    """seat/clone_id → (sid, session_file_mtime)"""
    out = {}
    try:
        cl = json.load(open(CLONES, encoding="utf-8")).get("clones") or []
    except Exception:
        return out
    for c in cl:
        sid = c.get("sid_current")
        p = os.path.join(SESSIONS, sid, "session.v4.jsonl.zstd") if sid else None
        mt = os.path.getmtime(p) if p and os.path.exists(p) else None
        for key in {c.get("clone_id"), c.get("parent_ag"), c.get("ledger_actor")}:
            if key:
                out[str(key)] = (sid, mt)
    return out


def load_roster_alias():
    """owner_seat 在台账里可能是中文名（陈正飞）/带职务（陈小九（VP））⇒ 归一到可投递的会话。
    返回 {别名: (sid, session_file_mtime)}"""
    out = {}
    try:
        agents = json.load(open(ROSTER, encoding="utf-8")).get("agents") or []
    except Exception:
        return out
    for a in agents:
        sid = a.get("session") or a.get("sessionId") or a.get("sid")
        p = os.path.join(SESSIONS, sid, "session.v4.jsonl.zstd") if sid else None
        mt = os.path.getmtime(p) if p and os.path.exists(p) else None
        for key in {a.get("ag"), a.get("display"), a.get("agAlias"),
                    (a.get("display") or "") + "（VP）", (a.get("display") or "") + "(VP)"}:
            if key:
                out[str(key)] = (sid, mt)
    return out


def resolve_owner(owner, sessions):
    """把台账 owner 归一成 (sid, mtime, resolved_name)；解析不出来返回 (None, None, None)"""
    if not owner:
        return (None, None, None)
    cands = [owner, str(owner).replace("（", "(").replace("）", ")")]
    stripped = str(owner).replace("（", "(").replace("）", ")").split("(")[0].strip()
    cands.append(stripped)
    for c in cands:
        if c in sessions:
            sid, mt = sessions[c]
            return (sid, mt, c)
    return (None, None, None)


def load_sent():
    rows = []
    if not os.path.exists(SENT):
        return rows
    for line in open(SENT, encoding="utf-8"):
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    return rows


def load_triage_override():
    """人工裁定表：{task_id: {reason, note}}，由 VP 写入；用于把"不该投但没超 14 天"的单压进 triage"""
    try:
        d = json.load(open(TRIAGE_OVERRIDE, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def load_triage_ids():
    ids = set()
    if os.path.exists(TRIAGE):
        for line in open(TRIAGE, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("task_id") and r.get("adjudication") in (None, "", "pending"):
                ids.add(r["task_id"])
    return ids


def overdue_tasks(reg, ref=None):
    ref = ref or now()
    out = []
    for tid, r in reg.items():
        st = str(r.get("status") or "").lower()
        if st in TERMINAL or st not in SLA_HOURS:
            continue
        ts = parse_ts(r.get("updated_ts") or r.get("created_ts"))
        if not ts:
            continue
        age_h = (ref - ts).total_seconds() / 3600.0
        limit = SLA_HOURS[st]
        if age_h > limit:
            out.append({
                "task_id": tid, "status": st, "age_h": round(age_h, 1),
                "over_sla_h": round(age_h - limit, 1),
                "owner": str(r.get("owner_seat") or r.get("owner") or ""),
                "title": str(r.get("title") or "")[:60],
                "updated_ts": r.get("updated_ts") or r.get("created_ts"),
            })
    out.sort(key=lambda x: -x["over_sla_h"])
    return out


def build_plan(reg, sent, sessions, limit=DEFAULT_LIMIT, ref=None, stale_days=STALE_DAYS,
               known_triage=None, override=None):
    ref = ref or now()
    today = ref.strftime("%Y-%m-%d")
    tasks = overdue_tasks(reg, ref)
    sent_recent = collections.defaultdict(list)
    for s in sent:
        ts = parse_ts(s.get("sent_at"))
        if ts and (ref - ts).total_seconds() <= DEDUPE_HOURS * 3600:
            sent_recent[("task", str(s.get("task_id")))].append(s)
            sent_recent[("owner", str(s.get("owner")))].append(s)

    known_triage = set(known_triage or ())
    override = override or {}
    selected, deferred, skipped, triage = [], [], [], []
    for t in tasks:
        tid, owner = t["task_id"], t["owner"]
        # 闸④ triage：超 14 天不动的不投，转 triage 桶（VP 逐条裁定：关闭/重设SLA/确实要做）
        if t["age_h"] > stale_days * 24:
            triage.append({**t, "reason": "stale_over_14d",
                           "triage_state": ("already" if tid in known_triage else "new")})
            continue
        # 闸④b 人工裁定表：VP 已判"不该投"的单压进 triage（不靠年龄，靠人判）
        if tid in override:
            triage.append({**t, "reason": str((override.get(tid) or {}).get("reason") or "override"),
                           "override_note": (override.get(tid) or {}).get("note"),
                           "triage_state": ("already" if tid in known_triage else "new")})
            continue

        # 闸⑦ blocked 不投递：blocked 的含义就是等别人/等外部；超 7 天先问"还成立吗"
        if t["status"] == "blocked":
            if t["age_h"] > BLOCKED_TRIAGE_DAYS * 24:
                triage.append({**t, "reason": "blocked_over_7d",
                               "triage_state": ("already" if tid in known_triage else "new")})
            else:
                skipped.append({**t, "reason": "gate7_blocked", "blocked_on": "blocked_upstream"})
            continue

        # 闸⑤ 裁决类走总裁台，不走调度投递
        if str(reg[tid].get("category") or "").upper() in NO_DISPATCH_CATEGORIES:
            skipped.append({**t, "reason": "gate5_awaiting_ruling", "blocked_on": "awaiting_ruling",
                            "category": reg[tid].get("category")})
            continue
        # 闸② 去重窗口
        if sent_recent.get(("task", tid)):
            skipped.append({**t, "reason": "gate2_dedupe_24h"})
            continue
        # 闸③ 只投能动的
        owner_sent = sent_recent.get(("owner", owner)) or []
        if owner_sent:
            acc = sessions.get(owner)
            owner_mt = acc[1] if acc else None
            responded = bool(owner_mt and parse_ts(t["updated_ts"]) and owner_mt > parse_ts(t["updated_ts"]).timestamp())
            if not responded:
                skipped.append({**t, "reason": "gate3_waiting_response", "blocked_on": "waiting_response"})
                continue
        if not owner:
            skipped.append({**t, "reason": "no_owner", "blocked_on": "unassigned"})
            continue
        _sid, _mt, _rn = resolve_owner(owner, sessions)
        if not _sid:
            skipped.append({**t, "reason": "gate6_no_session", "blocked_on": "no_session",
                            "resolved": _rn})
            continue
        t = {**t, "owner_session": _sid, "owner_resolved": _rn}
        # 闸① 单周期上限
        if len(selected) >= limit:
            deferred.append({**t, "reason": "gate1_cycle_limit"})
            continue
        selected.append(t)

    return {"ref": ref.isoformat(), "date": today, "overdue_total": len(tasks),
            "selected": selected, "deferred": deferred, "skipped": skipped, "triage": triage,
            # 影子模式要逐条覆盖「全部超期单」，不只是被投/被拦的那几桶
            "all_overdue": tasks}


def make_note(t, ref, seq, source):
    run_id = "dispatch-%s-%03d" % (ref.strftime("%Y%m%dT%H%M%S"), seq)
    why = "SLA 超期 %s 小时（%s，状态 %s，最后更新 %s）" % (
        t["over_sla_h"], t["task_id"], t["status"], t["updated_ts"])
    nxt = {
        "open": "认领并给出下一步（含预计完成时间）",
        "pending": "确认是否仍需做，不需要则关闭并写原因",
        "blocked": "回答卡在谁/什么，解卡后立刻回执",
        "proposed": "确认提案是否需要，需要则转执行，不需要则作废",
    }.get(t["status"], "确认状态并给出下一步")
    return {
        "task_id": t["task_id"],
        "owner": t["owner"],
        "why_now": why,
        "next_action": nxt,
        "deadline": (ref.replace(hour=9, minute=0, second=0, microsecond=0)
                     + datetime.timedelta(days=1)).isoformat(timespec="seconds"),
        "acceptance": "台账出现该单的状态变化或回执（task-update / outbox 回执任一），且写明下一步",
        "run_id": run_id,
        "source": source,
        "dedupe_key": "%s@%s" % (t["task_id"], ref.strftime("%Y-%m-%d")),
    }


def main() -> int:
    ap = _UP()
    ap.add_argument("--commit", action="store_true")
    ap.add_argument("--triage-only", action="store_true",
                    help="只把 triage 桶落盘（写 data/dispatch/triage.jsonl），不生成任何调度单")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    ap.add_argument("--source", default="TSK-GRV-181838")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--shadow", action="store_true",
                    help="0410-A 影子模式：逐条记录「若按规则表判会投/会拦哪一条」，零投递")
    ap.add_argument("--stale-days", type=int, default=STALE_DAYS,
                    help="超过 N 天不动 ⇒ 进 triage 桶（默认 14）")
    a = ap.parse_args()

    reg = load_registry()
    sent = load_sent()
    sessions = load_clone_sessions()
    sessions.update({k: v for k, v in load_roster_alias().items() if k not in sessions})

    if a.shadow:
        plan = build_plan(reg, sent, sessions, limit=a.limit, stale_days=a.stale_days,
                          known_triage=load_triage_ids(), override=load_triage_override())
        # 秒级：同分钟内两次运行（手跑 + timer）必须能区分，否则 7 天后无法按 run 复算
        run_id = "shadow-" + str(plan.get("ref") or "").replace(":", "").replace("+", "")[:17]
        ts = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        sel = {x["task_id"] for x in plan["selected"]}
        dec = {}
        for x in plan["selected"]:
            dec[x["task_id"]] = ("would_dispatch", "selected_within_limit", x.get("reason") or "sla_overdue")
        for x in plan["deferred"]:
            dec[x["task_id"]] = ("would_dispatch", "deferred_over_limit", x.get("reason") or "sla_overdue")
        for x in plan["skipped"]:
            dec[x["task_id"]] = ("would_skip", x.get("reason"), x.get("reason"))
        for x in plan["triage"]:
            dec[x["task_id"]] = ("would_triage", x.get("reason"), x.get("reason"))
        rows = []
        for x in (plan.get("all_overdue") or []):
            tid = x["task_id"]
            r = reg.get(tid) or {}
            decision, gate, reason = dec.get(tid, ("would_skip", "unknown", None))
            rows.append({"ts": ts, "run_id": run_id, "task_id": tid,
                         "decision": decision, "gate": gate, "reason": reason,
                         "in_limit": tid in sel,
                         "inputs": {"status": x.get("status"), "owner": x.get("owner"),
                                    "category": r.get("category"), "over_sla_h": round(x.get("age_h") or 0, 1),
                                    "sla_h": x.get("sla_h"), "age_h": round(x.get("age_h") or 0, 1),
                                    "updated_ts": x.get("updated_ts")},
                         "rule_version": SHADOW_RULES_VERSION,
                         "limit": a.limit, "shadow": True})
        path = SHADOW_LOG
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(json.dumps({"shadow": True, "run_id": run_id, "ts": ts, "path": path,
                          "rule_version": SHADOW_RULES_VERSION,
                          "rows": len(rows),
                          "would_dispatch": sum(1 for r in rows if r["decision"] == "would_dispatch"),
                          "would_skip": sum(1 for r in rows if r["decision"] == "would_skip"),
                          "would_triage": sum(1 for r in rows if r["decision"] == "would_triage"),
                          "delivered": 0}, ensure_ascii=False, indent=1))
        return 0

    if a.stats:
        cycles = collections.Counter(str(s.get("cycle")) for s in sent)
        per_task = collections.Counter(str(s.get("task_id")) for s in sent)
        dup = [k for k, v in per_task.items() if v > 1]
        print(json.dumps({"sent_total": len(sent), "cycles": len(cycles),
                          "tasks_repeated": len(dup),
                          "top_repeat": per_task.most_common(5)}, ensure_ascii=False, indent=1))
        return 0

    plan = build_plan(reg, sent, sessions, limit=a.limit, stale_days=a.stale_days,
                      known_triage=load_triage_ids(), override=load_triage_override())
    summary = {"overdue_total": plan["overdue_total"], "selected": len(plan["selected"]),
               "deferred": len(plan["deferred"]), "skipped": len(plan["skipped"]),
               "triage": len(plan["triage"]),
               "triage_new": sum(1 for x in plan["triage"] if x.get("triage_state") == "new"),
               "skipped_by_reason": dict(collections.Counter(x["reason"] for x in plan["skipped"])),
               "routable_owners": sum(1 for t in plan["selected"] if t.get("owner_session")),
               "triage_by_status": dict(collections.Counter(x["status"] for x in plan["triage"])),
               "triage_by_reason": dict(collections.Counter(x["reason"] for x in plan["triage"])),
               # 投 0 条必须是显式结论：漏跑与真 0 条要能分开（VP 2026-11-22 00:2x）
               "selected_reason": (None if plan["selected"] else
                                   "no_dispatch_this_cycle:" + ",".join(
                                       sorted({x["reason"] for x in plan["skipped"] + plan["deferred"] + plan["triage"]})
                                   ))}
    if not a.commit and not a.triage_only:
        print(json.dumps({"dry_run": True, **summary,
                          "selected_ids": [t["task_id"] for t in plan["selected"]],
                          "selected_owners": [(t["task_id"], t["owner"], t.get("owner_resolved")) for t in plan["selected"]],
                          "deferred_ids": [t["task_id"] for t in plan["deferred"]][:10]},
                         ensure_ascii=False, indent=1))
        return 0

    tri_new = [t for t in plan["triage"] if t.get("triage_state") == "new"]
    if tri_new:
        os.makedirs(DISPATCH_DIR, exist_ok=True)
        with open(TRIAGE, "a", encoding="utf-8") as tf:
            for t in tri_new:
                tf.write(json.dumps({"task_id": t["task_id"], "status": t["status"],
                                     "owner": t["owner"], "age_h": t["age_h"],
                                     "reason": t["reason"], "adjudication": "pending",
                                     "queued_at": now().isoformat(timespec="seconds"),
                                     "source": a.source}, ensure_ascii=False) + "\n")
    if a.triage_only:
        print(json.dumps({"triage_only": True, "triage_queued": len(tri_new),
                          "triage_file": os.path.relpath(TRIAGE, ROOT),
                          "selected_not_sent": len(plan["selected"])},
                         ensure_ascii=False, indent=1))
        return 0

    os.makedirs(OUTBOX, exist_ok=True)
    ref = datetime.datetime.fromisoformat(plan["ref"])
    written = []
    with open(SENT, "a", encoding="utf-8") as idx:
        for i, t in enumerate(plan["selected"], 1):
            note = make_note(t, ref, i, a.source)
            fp = os.path.join(OUTBOX, "%s-%s.json" % (t["task_id"], plan["date"]))
            json.dump(note, open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            idx.write(json.dumps({"run_id": note["run_id"], "task_id": t["task_id"],
                                  "owner": t["owner"], "cycle": ref.isoformat(timespec="seconds"),
                                  "sent_at": now().isoformat(timespec="seconds"),
                                  "path": os.path.relpath(fp, ROOT)}, ensure_ascii=False) + "\n")
            written.append(note["run_id"])
    cyc = os.path.join(ROOT, "reports", "dispatch-cycle-%s.json" % ref.strftime("%Y%m%dT%H%M%S"))
    json.dump({"cycle": ref.isoformat(timespec="seconds"), **summary,
               "selected": plan["selected"], "deferred": plan["deferred"], "skipped": plan["skipped"],
               "triage": plan["triage"]},
              open(cyc, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"committed": True, **summary, "run_ids": written,
                      "cycle_file": os.path.relpath(cyc, ROOT)}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
