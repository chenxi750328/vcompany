#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ack.py — 接单回执（AG 接到任务后的确定性确认接口）

总裁 2026-11-23（上午提出、下午再说一次）：「第一步要定的是 AG 接了任务之后的**回执的确定性接口**」。
问题：现在"接单"只发生在会话对话里 ⇒ dispatcher 不知道谁接了、什么时候交、第一步干什么，
     只能反复查反复催（今天 0440/0442 都这样）。

确定性来自三处**机械约束**：
  ① 必填字段缺失 ⇒ 拒绝（rc=20），不许"口头接单"
  ② 只认本单 owner（或 dispatcher 代签并注明），别人接单一律拒（rc=21）
  ③ 回执落 data/dispatch/ack.jsonl + 台账 ack_* 字段，append-only，可对账

用法：
  python3 tools/ack.py accept TSK-DEL-0442 --seat 陈正齐 --plan "…" --eta 16:30 --first-action "…"
  python3 tools/ack.py unacked [--window 0]        列出"还没人接"的单（不带前置条件，直接读台账）
  python3 tools/ack.py show TSK-DEL-0442
退出码：0 成功 / 3 台账无此单 / 20 字段缺失 / 21 非 owner 接单
"""
from __future__ import annotations
import argparse, datetime, json, os, sys
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from write_commit import commit_ledger  # TSK-DEC-0684：统一提交原语

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "data", "task-registry.jsonl")
ACKLOG = os.path.join(ROOT, "data", "dispatch", "ack.jsonl")
ROSTER = os.path.join(ROOT, "reports", "smartag-roster.json")
LIVE = ("open", "in_progress", "blocked", "pending")


def now():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def rows():
    out = {}
    with open(LEDGER, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            out[d.get("id")] = d
    return out


def seat_of(name):
    """席位名/ag_id → ag_id（只用于校验，不用于发消息）"""
    try:
        for a in json.load(open(ROSTER, encoding="utf-8")).get("agents", []):
            if name in (a.get("ag"), a.get("display")):
                return a.get("ag")
    except Exception:
        pass
    return name


def cmd_accept(a):
    rows_ = rows()
    d = rows_.get(a.task)
    if not d:
        print(json.dumps({"ok": False, "error": f"台账无此单: {a.task}", "rc": 3}, ensure_ascii=False))
        return 3
    miss = [k for k in ("plan", "eta", "first_action") if not str(getattr(a, k) or "").strip()]
    if miss:
        print(json.dumps({"ok": False, "code": "E_ACCEPT_MISSING_FIELDS",
                          "error": f"缺必填字段: {miss}（口头接单不算接单）", "rc": 20}, ensure_ascii=False))
        return 20
    seat = seat_of(a.seat)
    owner = str(d.get("owner_seat") or "")
    disp = str(d.get("dispatcher") or "")
    if seat != owner:
        if seat != disp or not a.on_behalf:
            print(json.dumps({"ok": False, "error": f"非本单 owner 不得接单：你是 {seat}，owner={owner}"
                              "（dispatcher 代签须加 --on-behalf '原因'）", "rc": 21}, ensure_ascii=False))
            return 21
    rec = {"task": a.task, "seat": seat, "at": now(), "plan": a.plan, "eta": a.eta,
           "first_action": a.first_action, "branch": a.branch or d.get("branch"),
           "on_behalf": a.on_behalf or "", "prev_status": d.get("status")}
    os.makedirs(os.path.dirname(ACKLOG), exist_ok=True)
    with open(ACKLOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    # 台账追加一行（ack_* 字段；不改其他字段）
    new = dict(d)
    new.update({"ack_status": "accepted", "ack_at": rec["at"], "ack_plan": a.plan,
                "ack_eta": a.eta, "ack_first_action": a.first_action,
                "ack_by": seat, "ack_branch": rec["branch"]})
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(new, ensure_ascii=False) + "\n")
    # 方向 B（VP 19:23 裁：选参数）：本行属于哪张卡是**已知的**（就是 ack 的那张）
    commit_ledger(LEDGER, task=d.get("id"))  # 落盘即提交（失败只落清单，不拒写）
    print(json.dumps({"ok": True, "task": a.task, "seat": seat, "eta": a.eta,
                      "ack_log": os.path.relpath(ACKLOG, ROOT)}, ensure_ascii=False))
    return 0


def cmd_unacked(a):
    rows_ = rows()
    out = []
    for tid, d in rows_.items():
        if d.get("status") not in LIVE:
            continue
        if d.get("ack_status") == "accepted":
            continue
        out.append({"task": tid, "owner": d.get("owner_seat"), "stage": d.get("stage"),
                    "status": d.get("status"), "updated": str(d.get("updated_ts") or "")[:16],
                    "branch": d.get("branch")})
    out.sort(key=lambda x: x["updated"])
    if a.json:
        print(json.dumps({"count": len(out), "items": out}, ensure_ascii=False, indent=1))
    else:
        for r in out:
            print(f"{r['task']:<20}{str(r['stage']):<6}{str(r['owner']):<15}{r['status']:<12}{r['updated']:<18}{r['branch'] or '—'}")
        print(f"\n未接单 {len(out)} 张（判据：open/in_progress 且台账无 ack_status=accepted）")
    return 0 if not out else 0


def cmd_show(a):
    d = rows().get(a.task)
    if not d:
        print(json.dumps({"ok": False, "error": "台账无此单"}, ensure_ascii=False))
        return 3
    print(json.dumps({k: d.get(k) for k in ("id", "status", "owner_seat", "ack_status", "ack_at",
                                            "ack_eta", "ack_plan", "ack_first_action", "ack_branch")},
                     ensure_ascii=False, indent=1))
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("accept"); p.add_argument("task")
    p.add_argument("--seat", required=True); p.add_argument("--plan", default="")
    p.add_argument("--eta", default=""); p.add_argument("--first-action", dest="first_action", default="")
    p.add_argument("--branch", default=""); p.add_argument("--on-behalf", dest="on_behalf", default="")
    p.set_defaults(fn=cmd_accept)
    p = sub.add_parser("unacked"); p.add_argument("--json", action="store_true"); p.set_defaults(fn=cmd_unacked)
    p = sub.add_parser("show"); p.add_argument("task"); p.set_defaults(fn=cmd_show)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
