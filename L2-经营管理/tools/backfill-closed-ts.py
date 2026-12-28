#!/usr/bin/env python3
"""backfill-closed-ts.py — TSK-DEL-0954/T5：迁移期漏写 closed_ts 的关单卡补录（CCB-20261210 §1.2.2① 残留处置）。

背景：
  closed_ts 写入契约由 TSK-GRV-0361（2026-12-02，commit f4bda5976/c7c854cce）落地。
  在那之前关单的卡里，有一批（末条 to=closed 边 ts ≥ 2026-11-29 CCB 裁决日）没写上 closed_ts
  —— 这是漏写路径的**残留存量**，不是写入器现在的缺陷（MISS_AFTER_FIX=0，12-02 后关的单全有）。

处置口径（裁决 §1.2.2③ + 红线「台账只追加不改」）：
  - **append 新行**，绝不重写存量行。新行 = 末行副本 + closed_ts=历史边 ts + 一条
    action=backfill_closed_ts 的留痕边（ledger-action-contract 已声明）。
  - closed_ts 必须取 **change_history 末条 to=closed 边的原始 ts 串**（不 reformt、不用 now）：
    T3 一致性门禁（gates.py）判「closed ⇒ closed_ts == 末条 to=closed 边 ts」，
    用 now 补写会当场把门禁打红。
  - since 之前关单的存量卡（含 125 张无 to=closed 边的 10 月种子卡）**不碰**——
    它们归处置清单 closure-fields-disposition.jsonl（T1），不伪造。
  - 默认 **dry-run**（只印计划）；--apply 才写；写时持 data/.task-registry.lock（与
    task-update 同一把 flock），锁内重验每张卡（status 仍 closed、closed_ts 仍空、
    末条 to=closed 边 ts 仍等于计划值）⇒ 幂等 + 防并发漂移。

用法：
  python3 tools/backfill-closed-ts.py                    # dry-run 计划
  python3 tools/backfill-closed-ts.py --apply            # 真补录 + 审计
  python3 tools/backfill-closed-ts.py --since 2026-11-29T00:00:00+08:00 --apply

rc：0 正常｜64 用法错（usage_rc A1）｜2 崩溃
"""
import datetime as dt
import fcntl
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data", "task-registry.jsonl")
LOCK = os.path.join(ROOT, "data", ".task-registry.lock")  # 与 task-update TASK_REG_LOCK 同一把
AUDIT = os.path.join(ROOT, "reports", "ccb", "closed-ts-backfill-audit.jsonl")
DEFAULT_SINCE = "2026-11-29T00:00:00+08:00"  # CCB-20261129 裁决日：此后的关单才属于漏写路径残留
TZ8 = dt.timezone(dt.timedelta(hours=8))


def _norm_offset(ts):
    """'+0800' → '+08:00'（台账两种偏移格式并存；比较前归一，落盘仍用原始串）。"""
    return re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", str(ts))


def _parse(ts):
    try:
        return dt.datetime.fromisoformat(_norm_offset(ts))
    except Exception:
        return None


def load_latest(path):
    """末行胜按 id（与复现脚本/门禁同口径）。返回 (latest dict, order list)。"""
    latest, order = {}, []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            tid = r.get("id")
            if not isinstance(tid, str) or not tid:
                continue
            if tid not in latest:
                order.append(tid)
            latest[tid] = r
    return latest, order


def last_closed_edge(row):
    """change_history 里最后一条 to=="closed" 的边（无 ⇒ None）。"""
    hist = row.get("change_history")
    if not isinstance(hist, list):
        return None
    last = None
    for e in hist:
        if isinstance(e, dict) and e.get("to") == "closed":
            last = e
    return last


def plan_targets(path, since=DEFAULT_SINCE, skipped_out=None):
    """返回 [(id, edge_ts_raw)]：closed ∧ closed_ts 空 ∧ 有 to=closed 边 ∧ 边 ts ≥ since。

    边 ts 解析失败的卡保守跳过，记入 skipped_out（若给 list）。
    """
    since_dt = _parse(since)
    latest, _ = load_latest(path)
    out, skipped_unparsable = [], []
    for tid in sorted(latest):
        row = latest[tid]
        if row.get("status") != "closed":
            continue
        if row.get("closed_ts"):
            continue
        edge = last_closed_edge(row)
        if not edge:
            continue  # 无边卡归处置清单（T1），不伪造
        ts_raw = edge.get("ts")
        ts_dt = _parse(ts_raw) if ts_raw else None
        if ts_dt is None:
            skipped_unparsable.append({"id": tid, "edge_ts": ts_raw})
            continue
        if since_dt is not None and ts_dt < since_dt:
            continue  # since 前存量 ⇒ 处置清单范畴
        out.append((tid, ts_raw))
    if skipped_out is not None:
        skipped_out.extend(skipped_unparsable)
    return out


def build_row(row, edge_ts, by, now):
    """新行 = 末行副本 + closed_ts=边 ts + backfill_closed_ts 留痕边。"""
    new = dict(row)
    new["closed_ts"] = edge_ts
    new["updated_ts"] = now
    ch = list(row.get("change_history") or [])
    ch.append({
        "action": "backfill_closed_ts",
        "from": None,
        "to": edge_ts,
        "ts": now,
        "by": by,
        "by_clone": by,
        "via": "tools/backfill-closed-ts.py",
        "edge_ts_source": "last to=closed edge in change_history (raw string, no reformat)",
        "reason": "TSK-DEL-0954/T5（CCB-20261210 §1.2.2① 残留处置）：迁移期关单路径漏写 "
                  "closed_ts；用历史边 ts 补录（非 now）；append-only 不重写存量行",
    })
    new["change_history"] = ch
    return new


def _now_iso8601():
    return dt.datetime.now(TZ8).isoformat(timespec="seconds")


def apply_backfill(path, plan, by, now=None, audit_path=None, lock_path=LOCK):
    """锁内逐卡重验后 append 新行。返回 {"backfilled": n, "skipped": [...], ...}。

    重验条件（任一不满足 ⇒ 跳过该卡，幂等 + 防并发）：
      status 仍 closed、closed_ts 仍空、末条 to=closed 边 ts 仍等于计划值。
    """
    if now is None:
        now = _now_iso8601()
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    fh = open(lock_path, "w", encoding="utf-8")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX)
        latest, _ = load_latest(path)
        backfilled, skipped, inherited = [], [], []
        lines_to_append = []
        for tid, edge_ts in plan:
            row = latest.get(tid)
            if row is None:
                skipped.append({"id": tid, "why": "card-gone"})
                continue
            if row.get("status") != "closed" or row.get("closed_ts"):
                skipped.append({"id": tid, "why": "state-changed-since-plan"})
                continue
            edge = last_closed_edge(row)
            if not edge or edge.get("ts") != edge_ts:
                skipped.append({"id": tid, "why": "edge-changed-since-plan"})
                continue
            new = build_row(row, edge_ts, by, now)
            # 形状门 defense-in-depth：**只校验本工具新增的那条边**（宁缺勿坏）。
            # 继承的存量形状问题（如 task-amend 旧惯例用 at 不用 ts）不挡合法补录，
            # 记入 inherited_shape_errors 交审计 + T1 处置清单（append-only，不重写存量）。
            sys.path.insert(0, os.path.join(ROOT, "tools"))
            try:
                from ledger_row import validate_history_entries as _vhe
                new_entry = new["change_history"][-1]
                errs = _vhe([new_entry])
                errs_inherited = _vhe(row.get("change_history"))
            except ImportError:
                errs, errs_inherited = [], []
            if errs:
                skipped.append({"id": tid, "why": "shape-gate:" + ";".join(errs)[:200]})
                continue
            if errs_inherited:
                inherited.append({"id": tid, "errors": errs_inherited[:10]})
            lines_to_append.append(json.dumps(new, ensure_ascii=False))
            backfilled.append({"id": tid, "closed_ts": edge_ts})
        if lines_to_append:
            with open(path, "a", encoding="utf-8") as f:
                for ln in lines_to_append:
                    f.write(ln + "\n")
        if audit_path and (backfilled or inherited):
            os.makedirs(os.path.dirname(audit_path), exist_ok=True)
            with open(audit_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({
                    "ts": now, "by": by, "task": "TSK-DEL-0954/T5",
                    "registry": path, "backfilled": backfilled, "skipped": skipped,
                    "inherited_shape_errors": inherited,
                }, ensure_ascii=False) + "\n")
        return {"backfilled": len(backfilled), "ids": [b["id"] for b in backfilled],
                "skipped": skipped, "inherited_shape_errors": inherited, "now": now}
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


def main():
    ap = _UP(description="closed_ts 迁移期漏写补录（默认 dry-run）")
    ap.add_argument("--registry", default=REG)
    ap.add_argument("--since", default=DEFAULT_SINCE,
                    help="只补末条 to=closed 边 ts ≥ 此值的卡（默认 CCB-20261129 裁决日）")
    ap.add_argument("--apply", action="store_true", help="真写（缺省 dry-run 只印计划）")
    ap.add_argument("--by", default=os.environ.get("TASK_ACTOR", "chenfangjin"))
    ap.add_argument("--audit", default=AUDIT)
    a = ap.parse_args()

    skipped_unparsable = []
    plan = plan_targets(a.registry, since=a.since, skipped_out=skipped_unparsable)
    print(json.dumps({
        "mode": "apply" if a.apply else "dry-run",
        "since": a.since,
        "count": len(plan),
        "targets": [{"id": i, "closed_ts": t} for i, t in plan],
        "skipped_unparsable": skipped_unparsable,
    }, ensure_ascii=False, indent=1))
    if not a.apply:
        return 0
    res = apply_backfill(a.registry, plan, by=a.by, audit_path=a.audit)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())