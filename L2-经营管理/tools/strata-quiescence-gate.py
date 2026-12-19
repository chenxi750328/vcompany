#!/usr/bin/env python3
"""Shared, machine-checkable quiescence gate for Strata A/B experiments.

Why this exists: an A/B variant requires stopping the *production* Strata
instance. The orchestrator AG is itself served by that instance, so "I am not
using it" cannot be a self-declaration — it must be read from the ledger.
This script makes the gate mechanical so neither side can claim quiescence
without evidence.

Sources (all live, no narration):
  1. ledger  /home/cx/dptest/reviews-site/data/subagent-routes.json
     -> per-session lastActivity for provider == strata
  2. process  pgrep -f 'engine/strata --serve'
  3. health   http://127.0.0.1:8080/api/health

Exit code 0 = gate open (safe to stop Strata).
Exit code 1 = gate closed (do not touch the instance).

Usage:
  python3 tools/strata-quiescence-gate.py --window 300
  python3 tools/strata-quiescence-gate.py --window 300 --json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request

LEDGER = "/home/cx/dptest/reviews-site/data/subagent-routes.json"
HEALTH = "http://127.0.0.1:8080/api/health"
LOCK = "/home/cx/dptest/tools/strata-window-lock.json"


def read_lock() -> dict | None:
    try:
        return json.load(open(LOCK, encoding="utf-8"))
    except Exception:
        return None


def declare_window(start: str, end: str, by: str) -> dict:
    lock = {"declaredBy": by, "start": start, "end": end, "declaredAt": time.strftime("%Y-%m-%d %H:%M:%S")}
    with open(LOCK, "w", encoding="utf-8") as f:
        json.dump(lock, f, ensure_ascii=False, indent=2)
    return lock


def strata_sessions(now_ms: float) -> list[dict]:
    try:
        rows = json.load(open(LEDGER, encoding="utf-8"))
    except Exception as e:
        return [{"error": f"ledger unreadable: {e}"}]
    out = []
    for r in rows:
        if r.get("provider") != "strata":
            continue
        la = r.get("lastActivity") or 0
        idle_s = (now_ms - la) / 1000.0 if la else None
        out.append({
            "sessionId": r.get("sessionId", "")[:12],
            "label": (r.get("label") or "")[:40],
            "requests": r.get("requests", 0),
            "idleSeconds": round(idle_s, 1) if idle_s is not None else None,
        })
    return out


def strata_pids() -> list[int]:
    try:
        out = subprocess.run(["pgrep", "-f", "engine/strata --serve"],
                             capture_output=True, timeout=10, text=True).stdout.split()
        return [int(x) for x in out]
    except Exception:
        return []


def health() -> dict:
    try:
        with urllib.request.urlopen(HEALTH, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        return {"error": str(e)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", type=int, default=300,
                    help="required seconds of zero strata activity (default 300)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--declare", nargs=3, metavar=("START", "END", "BY"),
                    help="declare a window lock, e.g. --declare 01:10 01:25 chenxiaojiu")
    ap.add_argument("--watch", type=int, default=0,
                    help="poll every 30s for N seconds; exit 1 as soon as activity appears")
    args = ap.parse_args()

    if args.declare:
        lock = declare_window(args.declare[0], args.declare[1], args.declare[2])
        print("window lock written:", json.dumps(lock, ensure_ascii=False))
        print("path:", LOCK)
        return 0

    if args.watch:
        deadline = time.time() + args.watch
        while time.time() < deadline:
            code = evaluate(args.window, as_json=False)
            if code != 0:
                print(f"GATE FLIPPED ({code}) — abort the experiment and restore")
                return code
            time.sleep(30)
        print(f"watch finished: gate stayed OPEN for {args.watch}s")
        return 0

    return evaluate(args.window, as_json=args.json)


def evaluate(window: int, as_json: bool) -> int:
    """Return 0 = OPEN, 1 = CLOSED, 3 = internal error.

    Exit code 3 exists so a crash is never misread as "gate closed": a
    transient failure must not silently block an experiment, and must not
    silently allow one either. Callers must treat 3 as "unknown", not as
    either OPEN or CLOSED.
    """
    try:
        return _evaluate(window, as_json)
    except Exception as e:
        print(f"GATE_ERROR: {type(e).__name__}: {e}")
        print("  meaning: unknown — do NOT treat as OPEN and do NOT treat as CLOSED")
        return 3


def _evaluate(window: int, as_json: bool) -> int:
    now_ms = time.time() * 1000
    sess = strata_sessions(now_ms)
    pids = strata_pids()
    h = health()
    lock = read_lock()

    active = [s for s in sess if s.get("idleSeconds") is not None and s["idleSeconds"] < window]
    max_idle = max([s["idleSeconds"] for s in sess if s.get("idleSeconds") is not None] or [0.0])

    result = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "windowSeconds": window,
        "strataSessions": len(sess),
        "activeWithinWindow": len(active),
        "longestIdleSeconds": max_idle,
        "strataPids": pids,
        "health": h,
        "windowLock": lock,
        "gateOpen": len(active) == 0 and len(pids) > 0,
        "blockers": [],
    }
    if active:
        result["blockers"].append(
            f"{len(active)} strata session(s) active within {window}s: "
            + ", ".join(f"{s['sessionId']} (idle {s['idleSeconds']}s)" for s in active[:6]))
    if not pids:
        result["blockers"].append("no strata --serve process found (instance already stopped?)")
    if h.get("error"):
        result["blockers"].append(f"health endpoint unreachable: {h['error']}")

    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("GATE OPEN" if result["gateOpen"] else "GATE CLOSED")
        print(f"  window={window}s  sessions={len(sess)}  active={len(active)}  longestIdle={max_idle}s")
        print(f"  pids={pids}  health={h.get('status', h)}")
        if lock:
            print(f"  declared window: {lock['start']}–{lock['end']} by {lock['declaredBy']}")
        for b in result["blockers"]:
            print("  blocker:", b)
    return 0 if result["gateOpen"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
