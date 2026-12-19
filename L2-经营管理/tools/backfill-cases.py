#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0452：从 outbox 回执的 acceptance_selfcheck 派生 test_cases（可审计、不编造）。

规则：
- 每条用例 = 回执原 item + 原 evidence 指针；不回执没有的内容不写。
- 派生条数必须 == acceptance_selfcheck 条数（断言；不等即拒绝写）。
- 回执无 acceptance_selfcheck（或字段为空）⇒ 拒绝派生，台账标 blocked。
- 只改 test_cases / cases_source / cases_checked；不改 status（blocked 反例除外），
  不放宽门禁：下游仍须逐条 --check-case 才能 done。

默认 dry-run；--apply 才追加台账行（append-only，最新行生效）。
"""
from __future__ import annotations

import argparse
import datetime
import fcntl
import glob
import hashlib
import json
import os
import sys

ROOT = os.environ.get("BACKFILL_ROOT") or "/home/cx/dptest"


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec="seconds")


def registry_path() -> str:
    return os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")


def receipt_paths(task_id: str) -> list[str]:
    return sorted(glob.glob(os.path.join(ROOT, "data", "*", "outbox", task_id + ".json")))


def load_receipt(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def latest_row(task_id: str, path: str) -> dict:
    cur = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("id") == task_id:
                    cur = r
    except FileNotFoundError:
        pass
    return cur


def _ev_text(ev) -> str:
    if ev is None:
        return ""
    if isinstance(ev, str):
        return ev.strip()
    return json.dumps(ev, ensure_ascii=False, sort_keys=True)


def derive(task_id: str, receipt: dict, receipt_file: str) -> dict:
    """纯函数：回执 → {ok, cases, reason, selfcheck_count, evidence_missing}。"""
    a = receipt.get("acceptance_selfcheck")
    if not isinstance(a, list) or not a:
        return {"ok": False, "reason": "E_NO_ACCEPTANCE_SELFCHECK", "cases": [], "selfcheck_count": 0,
                "evidence_missing": []}
    cases, missing = [], []
    for i, item in enumerate(a):
        if not isinstance(item, dict):
            return {"ok": False, "reason": "E_SELFCHECK_NOT_OBJECT[%d]" % i, "cases": [], "selfcheck_count": len(a),
                    "evidence_missing": []}
        text = str(item.get("item") or "").strip()
        ev = _ev_text(item.get("evidence"))
        if not text:
            return {"ok": False, "reason": "E_SELFCHECK_ITEM_EMPTY[%d]" % i, "cases": [], "selfcheck_count": len(a),
                    "evidence_missing": []}
        if not ev:
            missing.append(i)
            continue
        # 原文 item 不改写；evidence 以指针形式附在后面，可直接回点。
        cases.append("%s｜证据：%s" % (text, ev))
    if missing:
        return {"ok": False, "reason": "E_SELFCHECK_EVIDENCE_MISSING:%s" % ",".join(map(str, missing)),
                "cases": [], "selfcheck_count": len(a), "evidence_missing": missing}
    if len(cases) != len(a):
        return {"ok": False, "reason": "E_COUNT_MISMATCH:%d!=%d" % (len(cases), len(a)),
                "cases": [], "selfcheck_count": len(a), "evidence_missing": []}
    return {"ok": True, "reason": "ok", "cases": cases, "selfcheck_count": len(a), "evidence_missing": []}


def append_row(path: str, row: dict) -> None:
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "a+", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        f.seek(0)
        cur = {}
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("id") == row["id"]:
                cur = r
        # 以锁内最新行为基，防止读到旧行后覆盖别人的并发改动
        merged = dict(cur)
        merged.update(row)
        f.seek(0, os.SEEK_END)
        if f.tell() > 0:
            f.seek(f.tell() - 1)
            if f.read(1) != "\n":
                f.seek(0, os.SEEK_END)
                f.write("\n")
        f.seek(0, os.SEEK_END)
        f.write(json.dumps(merged, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def process(task_id: str, apply: bool, sample: int = 0) -> dict:
    reg = registry_path()
    cur = latest_row(task_id, reg)
    if not cur:
        return {"id": task_id, "ok": False, "action": "reject", "reason": "E_TASK_NOT_FOUND"}
    rp = receipt_paths(task_id)
    if not rp:
        result = {"id": task_id, "ok": False, "action": "blocked", "reason": "E_NO_RECEIPT",
                  "receipt": "", "count": 0}
        if apply:
            append_row(reg, {"id": task_id, "status": "blocked", "updated_ts": now_iso(),
                             "ev": "backfill-cases-blocked", "by": "backfill-cases",
                             "backfill_blocked_reason": result["reason"]})
        return result
    # 多份回执时优先带 acceptance_selfcheck 的那份；全都没有则在第一份上拒绝
    chosen = None
    for p in rp:
        try:
            d = load_receipt(p)
        except Exception:
            continue
        if isinstance(d.get("acceptance_selfcheck"), list) and d["acceptance_selfcheck"]:
            chosen = (p, d)
            break
    if chosen is None:
        p = rp[0]
        try:
            d = load_receipt(p)
            reason = "E_NO_ACCEPTANCE_SELFCHECK"
        except Exception as e:
            d, reason = {}, "E_RECEIPT_UNREADABLE:%s" % e
        result = {"id": task_id, "ok": False, "action": "blocked", "reason": reason,
                  "receipt": p, "count": 0, "existing_cases": len(cur.get("test_cases") or [])}
        if apply:
            append_row(reg, {"id": task_id, "status": "blocked", "updated_ts": now_iso(),
                             "ev": "backfill-cases-blocked", "by": "backfill-cases",
                             "backfill_blocked_reason": reason,
                             "backfill_receipt": p})
        return result
    p, d = chosen
    der = derive(task_id, d, p)
    result = {"id": task_id, "ok": der["ok"], "action": "derive" if der["ok"] else "reject",
              "reason": der["reason"], "receipt": p, "count": len(der["cases"]),
              "selfcheck_count": der["selfcheck_count"],
              "existing_cases": len(cur.get("test_cases") or []),
              "status": cur.get("status")}
    if sample:
        result["sample"] = der["cases"][:sample]
    if not der["ok"]:
        return result
    # T1 断言：派生条数必须等于回执自检条数（不是“差不多”）
    assert len(der["cases"]) == der["selfcheck_count"], "derived != selfcheck"
    if not apply:
        return result
    sha = hashlib.sha256(open(p, "rb").read()).hexdigest()
    row = {
        "id": task_id,
        "test_cases": der["cases"],
        "cases_checked": [],
        "cases_source": {
            "kind": "outbox_acceptance_selfcheck",
            "receipt": os.path.relpath(p, ROOT),
            "receipt_sha256": sha,
            "selfcheck_count": der["selfcheck_count"],
            "derived_count": len(der["cases"]),
            "derived_at": now_iso(),
            "derived_by": "backfill-cases (chenfangsi)",
            "original_case_count": len(cur.get("test_cases") or []),
            "selfcheck_ok": [bool(x.get("ok")) for x in d["acceptance_selfcheck"] if isinstance(x, dict)],
        },
        "updated_ts": now_iso(),
        "ev": "backfill-cases",
        "by": "backfill-cases",
    }
    append_row(reg, row)
    # 写后自检：最新行条数必须等于回执条数
    after = latest_row(task_id, reg)
    result["after_count"] = len(after.get("test_cases") or [])
    result["after_ok"] = result["after_count"] == der["selfcheck_count"]
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="从 outbox acceptance_selfcheck 派生 test_cases")
    ap.add_argument("--id", action="append", default=[], help="任务 id，可重复")
    ap.add_argument("--ids", default="", help="逗号分隔任务 id")
    ap.add_argument("--apply", action="store_true", help="追加台账（默认 dry-run）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--sample", type=int, default=0, help="输出前 N 条用例（抽样回点）")
    a = ap.parse_args()
    ids = list(a.id) + [x.strip() for x in a.ids.split(",") if x.strip()]
    if not ids:
        ap.error("至少给 --id 或 --ids")
    out = [process(i, a.apply, a.sample) for i in ids]
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for r in out:
            print("%s action=%s reason=%s receipt=%s %s/%s cases" % (
                r["id"], r["action"], r["reason"], r.get("receipt") or "-",
                r.get("count"), r.get("selfcheck_count", "?")))
            if r.get("sample"):
                for c in r["sample"]:
                    print("  - " + c)
    return 0 if all(r.get("ok") or r.get("action") == "blocked" for r in out) else 1


if __name__ == "__main__":
    raise SystemExit(main())
