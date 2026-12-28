#!/usr/bin/env python3
"""schedule 投递对账（TSK-DEL-0373 rev3）—— 只读。

判据（rev3，VP 2026-11-20 定稿）：
  lateness = deliveredAt - scheduledAt（逐条 occurrence，禁用 period 推算）
  ≤60s      ON_TIME
  60–600s   LATE_ACCEPTABLE（记 lateness，不报 FAIL）
  >600s     LATE_EXCEEDED（WARN，不报「丢失」）
  仅 records==0 且 now-scheduledAt >300s → SUSPECTED_LOST；≤300s → PENDING（不报丢失）
  inactive/查不到 → 停摆；task 层无 deliveryHistory → no_field（单列，不抛异常）
报告必带 session_busy：该会话在 scheduledAt 时刻是否在跑回合（读 session 日志 turn/start-turn/end；不可判定=None）
退出码：0 正常（含 WARN/LATE_EXCEEDED/停摆/无字段）；1 存在 active 且 SUSPECTED_LOST。
只读：不写 schedule.json、不写 storages。
"""
import argparse, json, os, sys, glob
from datetime import datetime, timezone

DEFAULT = os.path.expanduser("~/.dsh-02/storages/schedule.json")
SESSIONS_ROOT = os.path.expanduser("~/.dsh-02/sessions")
ON_TIME = 60
LATE_MAX = 600
LOST_GRACE = 300


def _ts(s):
    if not s or not isinstance(s, str):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


_MISSING = object()


def _records(v):
    if "deliveryHistory" in v:
        dh = v.get("deliveryHistory")
    else:
        rec = v.get("record") or {}
        dh = rec.get("deliveryHistory") if "deliveryHistory" in rec else _MISSING
    if dh is _MISSING:
        return [], "no_field", False
    earlier = False
    if isinstance(dh, dict):
        rows, earlier = (dh.get("records") or []), bool(dh.get("earlierRecordsUnavailable"))
    elif isinstance(dh, list):
        rows = dh
    else:
        rows = []
    out = []
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict):
            out.append({"scheduledAt": _ts(r.get("scheduledAt")), "deliveredAt": _ts(r.get("deliveredAt"))})
    return out, ("has_records" if out else "empty"), earlier


def _session_log(sid):
    for p in glob.glob(os.path.join(SESSIONS_ROOT, "*", sid, "session.v4.jsonl.zstd")):
        return p
    for p in glob.glob(os.path.join(SESSIONS_ROOT, "*", sid, "session.v4.jsonl.zst")):
        return p
    return None


def _iter_events(path):
    """流式逐行读 zstd（多帧，read_across_frames），只读。"""
    import io
    try:
        import zstandard as zstd
    except Exception:
        return
    dctx = zstd.ZstdDecompressor()
    with open(path, "rb") as fh:
        reader = dctx.stream_reader(fh, read_across_frames=True)
        for line in io.TextIOWrapper(reader, encoding="utf-8", errors="ignore"):
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except Exception:
                continue


def session_busy_at(sid, when):
    """True/False/None：when 时刻该会话是否在跑回合（turn/start 后、turn/end 前）。"""
    if not sid or when is None:
        return None
    path = _session_log(sid)
    if not path:
        return None
    try:
        open_turn = None
        for ev in _iter_events(path):
            t = ev.get("time")
            if not isinstance(t, (int, float)):
                continue
            et = _ts(ev.get("time_iso")) if ev.get("time_iso") else datetime.fromtimestamp(t / 1000, tz=timezone.utc)
            if et is None or et > when:
                continue
            typ = ev.get("type")
            if typ == "turn/start":
                open_turn = et
            elif typ in ("turn/end", "turn_end"):
                open_turn = None
        return open_turn is not None
    except Exception:
        return None


def audit(data, now=None, session_set=None, busy_fn=None):
    now = now or datetime.now(timezone.utc)
    rows = []
    for tid, v in ((data.get("tables") or {}).get("tasks") or {}).items():
        if not isinstance(v, dict):
            continue
        rec = v.get("record") or {}
        status = str(v.get("status") or "").lower()
        session = v.get("sessionId") or ""
        kind = rec.get("kind") or ""
        scheduled = _ts(rec.get("scheduledAt"))
        recs, history_state, earlier = _records(v)
        recs = sorted([r for r in recs if r["deliveredAt"]], key=lambda r: r["deliveredAt"])
        first = recs[0]["deliveredAt"] if recs else None
        last = recs[-1]["deliveredAt"] if recs else None
        lates = []
        for r in recs:
            base_r = r["scheduledAt"] or scheduled
            if r["deliveredAt"] and base_r:
                lates.append((r["deliveredAt"] - base_r).total_seconds())
        lates.sort()
        lateness = lates[-1] if lates else None          # 任务级：取最差一条（不拿首条代表）
        def _pct(p):
            if not lates: return None
            k = max(0, min(len(lates) - 1, int(round((len(lates) - 1) * p))))
            return round(lates[k], 1)
        lateness_p50, lateness_p90 = _pct(0.50), _pct(0.90)
        if history_state == "no_field":
            verdict = "NO_FIELD"
        elif status != "active" or (session_set is not None and session not in session_set):
            verdict = "停摆"
        elif history_state == "empty" or not recs:
            if scheduled is None:
                verdict = "PENDING"
            else:
                age = (now - scheduled).total_seconds()
                verdict = "SUSPECTED_LOST" if age > LOST_GRACE else "PENDING"
        elif not lates:
            verdict = "PENDING"
        elif any(x > LATE_MAX for x in lates):
            verdict = "LATE_EXCEEDED"
        elif any(x > ON_TIME for x in lates):
            verdict = "LATE_ACCEPTABLE"
        else:
            verdict = "ON_TIME"
        busy = busy_fn(session, scheduled) if (busy_fn and status == "active") else None
        rows.append({
            "id": rec.get("id") or tid, "sessionId": session, "status": status, "kind": kind,
            "scheduledAt": rec.get("scheduledAt"), "historyState": history_state,
            "earlierRecordsUnavailable": earlier, "firstDeliveredAt": first.isoformat() if first else None,
            "lastDeliveredAt": last.isoformat() if last else None, "latenessSeconds": round(lateness, 1) if lateness is not None else None,
            "latenessP50": lateness_p50, "latenessP90": lateness_p90,
            "latenessMax": round(max(lates), 1) if lates else None,
            "occurrences": len(recs),
            "occOnTime": sum(1 for x in lates if x <= ON_TIME),
            "occAcceptable": sum(1 for x in lates if ON_TIME < x <= LATE_MAX),
            "occExceeded": sum(1 for x in lates if x > LATE_MAX),
            "sessionBusy": busy, "verdict": verdict,
        })
    rows.sort(key=lambda r: (r["status"] != "active", r["id"]))
    bad = [r for r in rows if r["status"] == "active" and r["verdict"] == "SUSPECTED_LOST"]
    warn = [r for r in rows if r["status"] == "active" and r["verdict"] == "LATE_EXCEEDED"]
    return rows, bad, warn


def _fmt(rows):
    out = ["schedule-delivery-audit rev3（逐条 lateness；60/600 三档；300s 丢失门）",
           "id | session | status | kind | scheduledAt | history | first | last | lateness(p50/p90/max) | occ(o/a/x) | busy | verdict"]
    for r in rows:
        out.append(" | ".join(str(r[k] if r[k] is not None else "-") for k in
                   ("id", "sessionId", "status", "kind", "scheduledAt", "historyState",
                    "firstDeliveredAt", "lastDeliveredAt")) +
                   f" | {r['latenessP50']}/{r['latenessP90']}/{r['latenessMax']}" +
                   f" | {r['occOnTime']}/{r['occAcceptable']}/{r['occExceeded']}" +
                   f" | {r['sessionBusy'] if r['sessionBusy'] is not None else '-'} | {r['verdict']}")
    return "\n".join(out)


def _selftest():
    now = datetime(2026, 11, 20, 2, 0, 0, tzinfo=timezone.utc)
    def mk(tid, status, sched, dels):
        return {tid: {"sessionId": "s1", "status": status,
                      "record": {"id": tid, "kind": "every", "scheduledAt": sched},
                      "deliveryHistory": {"records": dels}}}
    def iso(m):
        return f"2026-11-20T02:{m:02d}:00.000Z"
    def d(sch, m):
        return [{"scheduledAt": sch, "deliveredAt": iso(m)}]
    cases = {}
    # 空记录：过点 100s（≤300）→ PENDING，不报丢失
    cases["空记录(100s)"] = ({"tables": {"tasks": mk("t-empty", "active", iso(1), [])}}, "PENDING", False)
    # 60s 边界 → ON_TIME
    cases["60s"] = ({"tables": {"tasks": mk("t-60", "active", iso(0), d(iso(0), 1))}}, "ON_TIME", False)
    # 600s 边界 → LATE_ACCEPTABLE（不 FAIL）
    cases["600s"] = ({"tables": {"tasks": mk("t-600", "active", "2026-11-20T01:50:00.000Z",
        [{"scheduledAt": "2026-11-20T01:50:00.000Z", "deliveredAt": "2026-11-20T02:00:00.000Z"}])}}, "LATE_ACCEPTABLE", False)
    # 900s → LATE_EXCEEDED（WARN，非丢失）
    cases["900s"] = ({"tables": {"tasks": mk("t-900", "active", "2026-11-20T01:45:00.000Z",
        [{"scheduledAt": "2026-11-20T01:45:00.000Z", "deliveredAt": "2026-11-20T02:00:00.000Z"}])}}, "LATE_EXCEEDED", False)
    # 300s 边界：records=0，now-sched=300 → PENDING
    cases["lost门300s"] = ({"tables": {"tasks": mk("t-300", "active", iso(55), [])}}, "PENDING", False)
    # 301s → SUSPECTED_LOST
    cases["lost门301s"] = ({"tables": {"tasks": mk("t-301", "active", "2026-11-20T01:54:59.000Z", [])}}, "SUSPECTED_LOST", True)
    # 停摆
    cases["停摆"] = ({"tables": {"tasks": mk("t-dead", "inactive", iso(0), [])}}, "停摆", False)
    # no_field
    nf = mk("t-nofield", "active", iso(0), [])
    del nf["t-nofield"]["deliveryHistory"]
    cases["无字段"] = ({"tables": {"tasks": nf}}, "NO_FIELD", False)
    # busy 透传
    cases["busy透传"] = ({"tables": {"tasks": mk("t-busy", "active", iso(0), d(iso(0), 1))}}, "ON_TIME", False, True)
    ok = True
    for name, spec in cases.items():
        data, want, want_bad = spec[0], spec[1], spec[2]
        busy_want = spec[3] if len(spec) > 3 else None
        rows, bad, warn = audit(data, now=now, session_set={"s1"},
                                busy_fn=(lambda s, t: busy_want) if busy_want is not None else None)
        got = rows[0]["verdict"] if rows else None
        busy_ok = busy_want is None or rows[0]["sessionBusy"] is busy_want
        good = got == want and bool(bad) == want_bad and busy_ok
        ok &= good
        print(("PASS" if good else "FAIL"), name, "→", got, "lost=", bool(bad), "warn=", len(warn), "busy=", rows[0]["sessionBusy"])
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=DEFAULT)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--session-set", default="")
    ap.add_argument("--no-busy", action="store_true", help="跳过 session_busy 扫描（快速模式）")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    with open(a.file, encoding="utf-8") as f:
        data = json.load(f)
    sset = set(x.strip() for x in a.session_set.split(",") if x.strip()) if a.session_set else None
    busy_fn = None if a.no_busy else session_busy_at
    rows, bad, warn = audit(data, session_set=sset, busy_fn=busy_fn)
    if a.json:
        print(json.dumps({"rows": rows, "lost": len(bad), "warn": len(warn)}, ensure_ascii=False, indent=1))
    else:
        print(_fmt(rows))
        active = [r for r in rows if r["status"] == "active"]
        inactive = [r for r in rows if r["status"] != "active"]
        print(f"\n合计 {len(rows)}｜active {len(active)}（异常 {len(bad)} + WARN {len(warn)}）｜inactive 停摆单列 {len(inactive)}（不计异常）")
        if active:
            print("active 明细：" + "；".join(f"{r['id'][:24]} {r['verdict']} p50/p90/max={r['latenessP50']}/{r['latenessP90']}/{r['latenessMax']}" for r in active))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
