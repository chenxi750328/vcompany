#!/usr/bin/env python3
"""rotation-table.py — 第二席核验轮值表 + 排班（TSK-DEC-0394，架构席 陈方弦 已接）。

架构席的 4 条边界（VP 转达，全部落实为字段/校验，不是注释）：
  B1 判据前置：交付件 commit + 证据(sha256 或路径) 必填；缺任一件 ⇒ 不耗 48h，
     立即回「不 PASS（缺 X）」并标 E_EVIDENCE_MISSING —— **空字段的行不许进队列**。
  B2 回避：他参与设计/出件的单不核。回避是**硬约束**，排班算法不得把自己排进自己的单；
     轮值席全回避 ⇒ 落 blocked_no_reviewer，不许"就近凑一个人"。
  B3 SLA：48h 从「进队时刻」起算，不是从交付时刻 ⇒ 必须存 in_queue_at 与 deadline_at 两个字段。
  B4 批量：单轮超 8 张「先到先核 + 同日同类合并核」；结论可挂多个单号（一对多）。

字段命名与 0393（批量裁决页，7 天 deferred）对齐：
  统一用 deadline_at + deadline_kind（sla_48h / deferred_7d）+ 数值 deadline_hours，
  不再各写各的 due/expire/deadline。

判据（架构席原话）：**表里任意一行，旁人只看这一行就能知道「谁该在什么时刻之前对哪份 commit 出结论」。**

用法：
  python3 tools/rotation-table.py --enqueue --task TSK-X --commit <sha> --evidence <sha256|路径> \
      --author chenfangxian [--designer chenfangxian] [--same-deliverable G1] [--by 陈小九]
  python3 tools/rotation-table.py --assign --round 1            # 排班（回避硬约束 + 每轮 ≤8）
  python3 tools/rotation-table.py --verdict --task TSK-X [--also TSK-Y,TSK-Z] \
      --result PASS|FAIL --why "…" --doc <复核件路径> --by 陈方弦
  python3 tools/rotation-table.py --list [--overdue]
  python3 tools/rotation-table.py --self-test                    # 盲测：本人单/缺 commit
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import sys

BASE = "/home/cx/dptest"
QUEUE = f"{BASE}/reports/rotation-queue.jsonl"
ROTATION = f"{BASE}/config/review-rotation.json"
LOG = f"{BASE}/reports/evidence/rotation-table.jsonl"
SLA_HOURS = 48
BATCH_CAP = 8
REVIEW_SKIP_HOURS = 24  # 缺证据时的回执时限（B1）


def now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))


def iso(dt=None):
    return (dt or now()).isoformat(timespec="seconds")


def rows():
    out = []
    if os.path.exists(QUEUE):
        for line in open(QUEUE, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def log(rec):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    rec = {"ts": iso(), **rec}
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def rotation():
    """轮值席名单（可配置）；缺配置时用当前已登记的两名复核席。"""
    try:
        d = json.load(open(ROTATION, encoding="utf-8"))
        seats = [s for s in (d.get("seats") or []) if s.get("clone_id")]
        if seats:
            return seats
    except Exception:
        pass
    return [{"clone_id": "chenfangxian", "name": "陈方弦"},
            {"clone_id": "chenfangjin", "name": "陈方锦"}]


def _is_sha(v, minlen=7):
    v = str(v or "").strip()
    return len(v) >= minlen and all(c in "0123456789abcdefABCDEF" for c in v)


def _is_sha256(v):
    v = str(v or "").strip()
    return len(v) == 64 and _is_sha(v, 64)


def validate_enqueue(row):
    """B1：缺件不许进队列。返回 problems 列表（空 = 可入队）。"""
    probs = []
    if not str(row.get("task_id") or "").strip():
        probs.append("E_EVIDENCE_MISSING: 缺单号")
    if not _is_sha(row.get("commit")):
        probs.append("E_EVIDENCE_MISSING: 缺交付件 commit（或不是 7-40 位 sha）")
    ev = str(row.get("evidence") or "").strip()
    if not ev:
        probs.append("E_EVIDENCE_MISSING: 缺证据（sha256 或文件路径）")
    elif not (_is_sha256(ev) or os.path.exists(ev) or ev.startswith(("reports/", "/home/"))):
        probs.append("E_EVIDENCE_MISSING: 证据既不是 sha256 也不是可解析路径")
    return probs


def enqueue(row):
    probs = validate_enqueue(row)
    if probs:
        row = {**row, "status": "rejected_evidence", "problems": probs,
               "rejected_at": iso(),
               "reject_deadline_at": (now() + datetime.timedelta(hours=REVIEW_SKIP_HOURS)).isoformat(timespec="seconds")}
        _append(row)
        log({"action": "enqueue_rejected", "task_id": row.get("task_id"), "problems": probs})
        return False, row
    in_q = now()
    row.update({
        "status": "queued",
        "in_queue_at": iso(in_q),
        # B3：到期时刻与入队时刻都存；SLA 从进队起算
        "deadline_at": (in_q + datetime.timedelta(hours=SLA_HOURS)).isoformat(timespec="seconds"),
        "deadline_kind": "sla_48h",
        "deadline_hours": SLA_HOURS,
        "avoid": sorted({str(x) for x in (row.get("avoid") or []) if str(x).strip()}),
        "verdict_round": 0,
        "reviewer": None,
    })
    row["id"] = "ROT-" + hashlib.sha256(
        (str(row.get("task_id")) + str(row.get("commit")) + iso(in_q)).encode()).hexdigest()[:10]
    _append(row)
    log({"action": "enqueue", "id": row["id"], "task_id": row.get("task_id"),
         "deadline_at": row["deadline_at"], "deadline_kind": "sla_48h"})
    return True, row


def _append(row):
    os.makedirs(os.path.dirname(QUEUE), exist_ok=True)
    with open(QUEUE, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _state():
    """按 id 收敛成最新状态（append-only 台账 + 派生视图）。"""
    latest = {}
    for r in rows():
        latest[r.get("id") or r.get("task_id")] = r
    return latest


def assign(round_no=1):
    """排班：B2 回避硬约束 + B3 先到先核 + B4 每轮 ≤8。

    回避来源：row["avoid"]（显式）+ author/designer 与轮值席相同（自动）。
    全部回避 ⇒ blocked_no_reviewer（不许凑人）。
    """
    seats = rotation()
    ids = [s["clone_id"] for s in seats]
    pending = [r for r in _state().values() if r.get("status") == "queued" and not r.get("reviewer")]
    pending.sort(key=lambda r: str(r.get("in_queue_at") or ""))
    batch, blocked = [], []
    used = {}  # 均衡：本轮的张数
    for r in pending[:BATCH_CAP]:
        avoid = set(r.get("avoid") or []) | {str(r.get("author") or ""), str(r.get("designer") or "")}
        cand = [s for s in seats if s["clone_id"] not in avoid]
        if not cand:
            blocked.append(r)
            continue
        # 负载最轻者优先，平票按轮值顺序
        pick = min(cand, key=lambda s: (used.get(s["clone_id"], 0), ids.index(s["clone_id"])))
        used[pick["clone_id"]] = used.get(pick["clone_id"], 0) + 1
        r2 = {**r, "reviewer": pick["clone_id"], "reviewer_name": pick.get("name"),
              "status": "in_review", "verdict_round": int(r.get("verdict_round") or 0) + 1,
              "assigned_round": round_no, "assigned_at": iso()}
        batch.append(r2)
        _append(r2)
        log({"action": "assign", "id": r.get("id"), "task_id": r.get("task_id"),
             "reviewer": pick["clone_id"], "round": round_no})
    for r in blocked:
        r2 = {**r, "status": "blocked_no_reviewer",
              "blocked_reason": "所有轮值席均为出单/设计方（回避硬约束）"}
        _append(r2)
        log({"action": "blocked_no_reviewer", "id": r.get("id"), "task_id": r.get("task_id")})
    return batch, blocked


# 失败不是一种失败：三种成因给三个错误码（VP 2026-11-21：禁止把非 0 返回归并成一个通用标签）
E_CODE_RESULT = 31      # result 取值非法
E_CODE_WHY = 32         # 缺结论理由
E_CODE_DOC = 33         # 缺复核件指针
E_CODE_TASKS = 34       # 没给单号


def verdict(task_ids, result, why, doc, by):
    """出结论：B4 一对多（同一交付件多单共用一个结论，逐单抄送）。"""
    if not task_ids:
        print(f"[E{E_CODE_TASKS}] 没有单号：结论必须挂到至少一个 task_id", file=sys.stderr)
        raise SystemExit(E_CODE_TASKS)
    if result not in ("PASS", "FAIL"):
        print(f"[E{E_CODE_RESULT}] result={result!r} 非法，只能是 PASS / FAIL", file=sys.stderr)
        raise SystemExit(E_CODE_RESULT)
    if not str(why or "").strip():
        print(f"[E{E_CODE_WHY}] 缺 why：说不出理由的结论不能落库（无证据的 PASS 等于没核）", file=sys.stderr)
        raise SystemExit(E_CODE_WHY)
    if not str(doc or "").strip():
        print(f"[E{E_CODE_DOC}] 缺 doc：必须给出复核件路径，旁人才能回查", file=sys.stderr)
        raise SystemExit(E_CODE_DOC)
    recs = []
    for tid in task_ids:
        recs.append({"task_ids": task_ids, "task_id": tid, "result": result, "why": why,
                     "verdict_doc": doc, "verified_by_ag": by, "status": "verdict_recorded",
                     "verdict_at": iso(),
                     "note": "verified_by_ag 由复核席签名；台账由 VP 补，复核席不碰台账"})
        _append(recs[-1])
    log({"action": "verdict", "task_ids": task_ids, "result": result, "by": by, "doc": doc})
    return recs


def list_rows(overdue_only=False):
    out = []
    for r in _state().values():
        if overdue_only:
            if r.get("status") not in ("queued", "in_review"):
                continue
            if str(r.get("deadline_at") or "") >= iso():
                continue
        out.append(r)
    return out


def self_test():
    """VP 要的盲测 + 我自己加的：本人单、缺 commit、回避全命中、一对多。"""
    global QUEUE, LOG
    tmpq, tmpl = "/tmp/rot-test.jsonl", "/tmp/rot-test-log.jsonl"
    for p in (tmpq, tmpl):
        if os.path.exists(p):
            os.remove(p)
    QUEUE, LOG = tmpq, tmpl
    ok = True

    def chk(name, cond):
        nonlocal ok
        print(("  ✅ " if cond else "  ❌ ") + name)
        ok = ok and cond

    # ① 本人单：作者=陈方弦 ⇒ 不得排给他
    good, r1 = enqueue({"task_id": "T-SELF", "commit": "abcdef1234",
                        "evidence": "reports/dec-0397-baseline.md", "author": "chenfangxian",
                        "by": "陈小九"})
    chk("B1 完整件可入队", good)
    batch, blocked = assign(1)
    got = {b["task_id"]: b["reviewer"] for b in batch}
    chk("B2 本人单不排给自己", got.get("T-SELF") == "chenfangjin")
    chk("B3 入队即写 deadline_at(48h)",
        r1.get("deadline_at") and r1.get("deadline_kind") == "sla_48h")
    # ② 缺 commit ⇒ 不许进队列
    bad, r2 = enqueue({"task_id": "T-NOCOMMIT", "commit": "", "evidence": "x", "author": "x"})
    chk("B1 缺 commit 拒收(E_EVIDENCE_MISSING)",
        (not bad) and any("E_EVIDENCE_MISSING" in p for p in r2.get("problems") or []))
    chk("B1 拒收项状态不是 queued", r2.get("status") == "rejected_evidence")
    # ③ 回避全命中 ⇒ blocked_no_reviewer，不许凑人
    ok3, _ = enqueue({"task_id": "T-ALL-AVOID", "commit": "deadbeef99",
                      "evidence": "reports/dec-0397-baseline.md",
                      "author": "chenfangxian", "designer": "chenfangjin"})
    b2, bl2 = assign(2)
    chk("B2 全回避 → blocked_no_reviewer",
        any(b.get("task_id") == "T-ALL-AVOID" for b in bl2))
    # ④ 一对多结论
    recs = verdict(["T-A", "T-B"], "FAIL", "证据缺第③项用例", "reports/x.md", "chenfangxian")
    chk("B4 一对多：两条记录同挂 task_ids", len(recs) == 2 and recs[0]["task_ids"] == ["T-A", "T-B"])
    print("结论", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--enqueue", action="store_true")
    ap.add_argument("--task")
    ap.add_argument("--commit")
    ap.add_argument("--evidence")
    ap.add_argument("--author", default="")
    ap.add_argument("--designer", default="")
    ap.add_argument("--avoid", default="", help="逗号分隔的回避 clone_id")
    ap.add_argument("--same-deliverable", default="", help="同一交付件分组键（B4 合并核）")
    ap.add_argument("--by", default="")
    ap.add_argument("--assign", type=int, metavar="ROUND")
    ap.add_argument("--verdict", action="store_true")
    ap.add_argument("--also", default="", help="同交付件的其它单号，逗号分隔")
    ap.add_argument("--result", default="")
    ap.add_argument("--why", default="")
    ap.add_argument("--doc", default="")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--overdue", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()

    if a.self_test:
        return self_test()
    if a.enqueue:
        row = {"task_id": a.task, "commit": a.commit, "evidence": a.evidence,
               "author": a.author, "designer": a.designer or a.author,
               "avoid": [x for x in a.avoid.split(",") if x], "same_deliverable": a.same_deliverable,
               "by": a.by}
        ok, out = enqueue(row)
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0 if ok else 1
    if a.assign is not None:
        batch, blocked = assign(a.assign)
        print(json.dumps({"assigned": [{"task": b["task_id"], "reviewer": b.get("reviewer_name") or b["reviewer"],
                                        "deadline_at": b["deadline_at"]} for b in batch],
                          "blocked_no_reviewer": [b["task_id"] for b in blocked]}, ensure_ascii=False, indent=1))
        return 0
    if a.verdict:
        tids = [x for x in [a.task] + (a.also.split(",") if a.also else []) if x]
        print(json.dumps(verdict(tids, a.result, a.why, a.doc, a.by or "reviewer"), ensure_ascii=False, indent=1))
        return 0
    if a.list:
        print(json.dumps(list_rows(a.overdue), ensure_ascii=False, indent=1))
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
