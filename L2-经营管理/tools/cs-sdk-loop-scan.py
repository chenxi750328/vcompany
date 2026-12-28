#!/usr/bin/env python3
"""CS-SDK 席只读扫描：本席/对照会话的循环判定与长任务形态。不改任何被测物。"""
from __future__ import annotations

import collections
import importlib.util
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path("/home/cx/.dsh-02/sessions")
SEATS = {
    "CS-SDK": "session-a8d9c16f-b827-4394-9c1c-78d068382b75",
    "CS-CLI": "session-b1179c64-f7c2-4ce2-95e3-85ea28eea901",
    "CS-BRG": "session-222b6a9c-5d1a-46e9-8074-48fe38d0e2e0",
    "QWFN1010": "session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6",
    "QWFN21010": "session-9aac75fc-e674-4d80-aa44-f9b1a2348e53",
}


def load_ld():
    spec = importlib.util.spec_from_file_location("ld", "/home/cx/dptest/tools/loop-detector.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_events(sid: str):
    cands = list(ROOT.rglob(f"{sid}/session.v4.jsonl.zstd"))
    if not cands:
        return [], None
    p = cands[0]
    raw = subprocess.run(["zstd", "-dc", str(p)], capture_output=True, timeout=300).stdout
    ev = []
    for line in raw.decode("utf-8", "replace").split("\n"):
        if line.startswith("{"):
            try:
                ev.append(json.loads(line))
            except Exception:
                continue
    return ev, p


def event_types(ev):
    return collections.Counter(e.get("type") for e in ev)


def zero_text_runs(per):
    turns = sorted(t for t in per if t is not None)
    runs, cur = [], []
    for t in turns:
        m = per[t]
        if m.get("textLen", 0) == 0 and m.get("calls"):
            cur.append((t, len(m["calls"])))
        else:
            if len(cur) >= 2:
                runs.append(cur)
            cur = []
    if len(cur) >= 2:
        runs.append(cur)
    return runs


def main() -> int:
    import _cli
    _cli.parse_args(prog="tools/cs-sdk-loop-scan.py",
                    description="CS-SDK session-log 读取扫描")
    ld = load_ld()
    print("== hashes ==")
    for p in (
        "/home/cx/dptest/tools/loop-detector.py",
        "/home/cx/.dsh-02/profiles/web/plugins/loop-recovery.js",
    ):
        h = subprocess.check_output(["sha256sum", p], text=True).strip()
        print(h)

    ev = []
    for i in range(9):
        ev += [ld._c(1, i, "same"), ld._r(1, i, "same output")]
    for i in range(9, 300):
        ev += [ld._c(1, i, f"c{i}"), ld._r(1, i, f"r{i}")]
    ev += [ld._a(1, 300, "")]
    per = ld.turn_metrics(ev)
    g, h, d = ld.judge(per[1], ld.RUNTIME)
    print("\n== C6 9/300 ==")
    print(json.dumps({
        "loop": g, "signals": h,
        "worst_over_n": d["maxIdenticalResultRun"] / d["calls"],
        "calls": d["calls"], "maxIdenticalResultRun": d["maxIdenticalResultRun"],
        "textLen": d["textLen"],
    }, ensure_ascii=False))

    print("\n== seats ==")
    for label, sid in SEATS.items():
        events, path = load_events(sid)
        types = event_types(events)
        per = ld.turn_metrics(events) if events else {}
        loops = []
        high = []
        zero = []
        for turn in sorted(t for t in per if t is not None):
            g, hits, detail = ld.judge(per[turn], ld.RUNTIME)
            if g:
                loops.append({"turn": turn, "signals": hits, **{k: detail.get(k) for k in ("calls", "textLen", "novelty")}})
            if detail.get("calls", 0) >= 15:
                high.append({"turn": turn, "loop": g, "signals": hits, "calls": detail.get("calls"), "textLen": detail.get("textLen"), "novelty": detail.get("novelty")})
            if per[turn].get("textLen", 0) == 0 and per[turn].get("calls"):
                zero.append({"turn": turn, "calls": len(per[turn]["calls"])})
        runs = zero_text_runs(per)
        print(json.dumps({
            "seat": label,
            "session": sid,
            "events": len(events),
            "hasToolCall": types.get("tool/call", 0),
            "hasToolResult": types.get("tool/result", 0),
            "turns": len([t for t in per if t is not None]),
            "loops": loops,
            "zeroTextWithCalls": zero[:12],
            "zeroTextWithCallsN": len(zero),
            "consecutiveZeroRuns": [
                {"from": r[0][0], "to": r[-1][0], "turns": len(r), "calls": sum(c for _, c in r)}
                for r in runs
            ],
            "highCallTurns": high,
        }, ensure_ascii=False))

    events, _ = load_events(SEATS["CS-SDK"])
    self_n = other_n = 0
    samples = []
    sid = SEATS["CS-SDK"]
    for e in events:
        if e.get("type") != "tool/call":
            continue
        args = (e.get("data") or {}).get("arguments") or ""
        if "session.v4.jsonl.zstd" not in args and "zstd -dc" not in args and sid not in args:
            continue
        kind = "SELF" if sid in args else "OTHER"
        if kind == "SELF":
            self_n += 1
        else:
            other_n += 1
        if len(samples) < 6:
            samples.append({"kind": kind, "turn": (e.get("data") or {}).get("turn"), "args": args[:160]})
    print("\n== CS-SDK session-log reads ==")
    print(json.dumps({"selfThisSid": self_n, "otherOrGeneric": other_n, "samples": samples}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
