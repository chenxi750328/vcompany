#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ledger-reader.py — 台账唯一读入口（TSK-DEL-0467）。

口径：
  - 状态/阻塞理由只认顶层 revert_reason；change_history[].reason 只作动作注记。
  - 统计前必须过滤 from==to 的同态重写；不得用 updated_ts 给状态历史定序。
  - 读到不可信输入（空文件/坏行/坏时间戳/同态占比>0 未声明过滤）必须 exit≠0，
    并打印读数面：行数 + sha256[:8] + as-of。
"""
import collections
import datetime as _dt
import hashlib
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "/home/cx/dptest"
DEFAULT_REG = os.path.join(BASE, "data/task-registry.jsonl")
STATUS_PREFIXES = ("NODISPATCH:", "WAITSEAT:", "WAITEXTERNAL:")
STATUS_WORDS = re.compile(r"^(NODISPATCH|WAITSEAT|WAITEXTERNAL):|撤销误标|stale|阻塞|待派|无 dispatcher|不派单", re.I)


def now_iso():
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sha8(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:8]


def readout(path, rows=None, lines=None):
    return {
        "path": os.path.abspath(path),
        "lines": lines if lines is not None else len(rows or []),
        "sha256_8": sha8(path) if os.path.exists(path) else None,
        "as_of": now_iso(),
    }


def die(code, message, ro):
    print(json.dumps({"ok": False, "code": code, "message": message, "readout": ro},
                     ensure_ascii=False, indent=1), file=sys.stderr)
    raise SystemExit(2)


def parse_ts(value):
    if value in (None, ""):
        return None
    s = str(value).strip()
    try:
        return _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def load(path, expect_lines=None):
    if not os.path.exists(path):
        die("E_NO_FILE", "台账文件不存在", readout(path, [], 0))
    raw = open(path, "rb").read()
    if not raw.strip():
        die("E_EMPTY", "台账为空，不能按默认值继续", readout(path, [], 0))
    rows, bad = [], []
    for no, line in enumerate(raw.decode("utf-8", "replace").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except Exception as e:
            bad.append({"line": no, "error": str(e)[:80]})
            continue
        if not isinstance(obj, dict):
            bad.append({"line": no, "error": "not object"})
            continue
        rows.append(obj)
    ro = readout(path, rows, len(rows))
    if bad:
        die("E_BAD_JSONL", "台账含不可解析行", {**ro, "bad_lines": bad[:20]})
    if not rows:
        die("E_NO_ROWS", "台账无有效行", ro)
    if expect_lines is not None and len(rows) != expect_lines:
        die("E_LINE_COUNT", "行数不符：期望 %d，实际 %d" % (expect_lines, len(rows)), ro)
    if not any("id" in r for r in rows):
        die("E_MISSING_COLUMN", "缺少 id 列，不能按默认值继续", ro)
    if not any("status" in r for r in rows):
        die("E_MISSING_COLUMN", "缺少 status 列，不能按默认值继续", ro)
    bad_ts = []
    for i, r in enumerate(rows, 1):
        for key in ("updated_ts", "created_ts"):
            v = r.get(key)
            if v not in (None, "") and parse_ts(v) is None:
                bad_ts.append({"line": i, "id": r.get("id"), "field": key, "value": str(v)[:80]})
        for h in (r.get("change_history") or []):
            if isinstance(h, dict) and h.get("ts") not in (None, "") and parse_ts(h.get("ts")) is None:
                bad_ts.append({"line": i, "id": r.get("id"), "field": "change_history.ts",
                               "value": str(h.get("ts"))[:80]})
    if bad_ts:
        die("E_BAD_TS", "台账含不可解析时间戳，不能按默认值继续", {**ro, "bad_timestamps": bad_ts[:20]})
    return rows, ro


def latest(rows):
    out = {}
    for r in rows:
        out[r.get("id")] = r
    return out


def _stable(v):
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, sort_keys=True)
    return v


def scoped_changes(rows, scope):
    """all=全行累加（存储冗余）；fold=按 id 取最后一行；dedup=事件级去重。"""
    if scope == "fold":
        rows = list(latest(rows).values())
    seen = set()
    for row in rows:
        for h in (row.get("change_history") or []):
            if not isinstance(h, dict) or "from" not in h or "to" not in h:
                continue
            if scope == "dedup":
                key = (row.get("id"), _stable(h.get("ts")), _stable(h.get("field")),
                       _stable(h.get("from")), _stable(h.get("to")))
                if key in seen:
                    continue
                seen.add(key)
            yield row, h


def same_state_stats(rows, scope="fold"):
    total = same = 0
    for _, h in scoped_changes(rows, scope):
        total += 1
        if h.get("from") == h.get("to"):
            same += 1
    return {"scope": scope, "entries": total, "same_state": same,
            "ratio": round(same / total, 4) if total else 0.0}


def today_changes(rows, filtered, scope="fold"):
    today = _dt.date.today().isoformat()
    n = 0
    for _, h in scoped_changes(rows, scope):
        if filtered and h.get("from") == h.get("to"):
            continue
        ts = parse_ts(h.get("ts"))
        if ts and ts.date().isoformat() == today:
            n += 1
    return n


def require_filter(args, rows, ro):
    st = same_state_stats(rows, args.scope)
    if st["same_state"] and not args.filtered and not args.allow_unfiltered:
        die("E_UNFILTERED",
            "检测到 from==to 同态重写 %d/%d（%s）；须显式 --filtered 后再统计" %
            (st["same_state"], st["entries"], st["ratio"]), {**ro, **st})
    return st


def field_misuse(rows, scope="fold"):
    """列出 change_history[].reason 承载状态理由的候选；逐条带 id/from/to/ts。"""
    same, actual = [], []
    for row, h in scoped_changes(rows, scope):
        reason = str(h.get("reason") or "").strip()
        if not reason or not STATUS_WORDS.search(reason):
            continue
        item = {"id": row.get("id"), "from": h.get("from"), "to": h.get("to"),
                "ts": h.get("ts"), "reason": reason}
        if h.get("from") == h.get("to"):
            same.append(item)
        else:
            actual.append(item)
    return {
        "scope": scope,
        "same_state_entries": len(same),
        "same_state_rows": len({x["id"] for x in same}),
        "actual_transition_entries": len(actual),
        "actual_transition_rows": len({x["id"] for x in actual}),
        "same_state": same,
        "actual_transition": actual,
    }


def blocked_inventory(rows):
    lat = latest(rows)
    blocked = {k: v for k, v in lat.items() if str(v.get("status")) == "blocked"}
    groups = collections.defaultdict(list)
    for tid, row in blocked.items():
        reason = str(row.get("revert_reason") or "").strip()
        p = next((x for x in STATUS_PREFIXES if reason.startswith(x)), None)
        groups[p or "uncategorized"].append({
            "id": tid,
            "owner": row.get("owner_seat") or row.get("owner"),
            "revert_reason": reason,
            "updated_ts": row.get("updated_ts"),
        })
    for key in groups:
        groups[key].sort(key=lambda x: str(x["id"]))
    total = len(blocked)
    covered = sum(len(v) for v in groups.values())
    if covered != total:
        raise SystemExit("分类合计 %d != blocked 总数 %d" % (covered, total))
    return {"total": total, "groups": dict(groups),
            "counts": {k: len(v) for k, v in sorted(groups.items())},
            "uncategorized_expected": 3}


def status_history(rows, tid, filtered):
    lat = latest(rows)
    row = lat.get(tid)
    if not row:
        return None
    hist = []
    for h in (row.get("change_history") or []):
        if not isinstance(h, dict) or "from" not in h or "to" not in h:
            continue
        if filtered and h.get("from") == h.get("to"):
            continue
        hist.append(h)
    # 定序：状态理由首次进入 change_history 的 ts；没有则退回 updated_ts，绝不用 updated_ts 给同态重写定序
    revert = str(row.get("revert_reason") or "").strip()
    reason_ts = None
    if revert:
        for h in (row.get("change_history") or []):
            if isinstance(h, dict) and str(h.get("reason") or "").strip() == revert:
                reason_ts = h.get("ts")
                break
    return {
        "id": tid,
        "status": row.get("status"),
        "revert_reason": revert or None,
        "reason_first_ts": reason_ts,
        "updated_ts": row.get("updated_ts"),
        "history": hist,
        "filtered": filtered,
    }


def main():
    ap = _UP(description="台账唯一读入口")
    ap.add_argument("--registry", default=DEFAULT_REG)
    ap.add_argument("--mode", choices=("stats", "blocked", "status-history", "field-misuse", "lens"),
                    default="stats")
    ap.add_argument("--task", default="")
    ap.add_argument("--scope", choices=("all", "fold", "dedup"), default="fold")
    ap.add_argument("--expect-lines", type=int, default=None)
    ap.add_argument("--filtered", action="store_true", help="已显式过滤 from==to")
    ap.add_argument("--allow-unfiltered", action="store_true", help="仅诊断用：允许读未过滤统计")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    rows, ro = load(args.registry, args.expect_lines)
    st = same_state_stats(rows, args.scope)
    if st["same_state"] and not args.filtered and args.mode not in ("blocked", "field-misuse", "lens"):
        if args.mode == "status-history" or not args.allow_unfiltered:
            die("E_UNFILTERED",
                "检测到 from==to 同态重写 %d/%d（%s）；须显式 --filtered 后再出结论" %
                (st["same_state"], st["entries"], st["ratio"]), {**ro, **st})
    if args.mode == "stats":
        out = {"readout": ro, "same_state": st,
               "today_status_changes": {"unfiltered": today_changes(rows, False, args.scope),
                                        "filtered": today_changes(rows, True, args.scope)},
               "filtered": args.filtered}
    elif args.mode == "blocked":
        out = {"readout": ro, "blocked": blocked_inventory(rows)}
    elif args.mode == "field-misuse":
        out = {"readout": ro, "field_misuse": field_misuse(rows, args.scope)}
    elif args.mode == "lens":
        lenses = {}
        for scope in ("all", "fold", "dedup"):
            fm = field_misuse(rows, scope)
            lenses[scope] = {
                "same_state": same_state_stats(rows, scope),
                "today_status_changes": {
                    "unfiltered": today_changes(rows, False, scope),
                    "filtered": today_changes(rows, True, scope),
                },
                "field_misuse": {k: fm[k] for k in
                                  ("same_state_entries", "same_state_rows",
                                   "actual_transition_entries", "actual_transition_rows")},
            }
        out = {"readout": ro, "lenses": lenses}
    else:
        if not args.task:
            die("E_NO_TASK", "status-history 需要 --task", ro)
        hist = status_history(rows, args.task, args.filtered)
        if hist is None:
            die("E_NO_TASK_ID", "台账无此 task", {**ro, "task": args.task})
        out = {"readout": ro, "status_history": hist, "same_state": st}
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
