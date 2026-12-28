#!/usr/bin/env python3
"""strata-fallback-gate —— 兜底判据（判据2）：只在判据1（QWFN1004 的门禁）判 OPEN 后做【确认】，
永不单独授权。退出码：0=OPEN 1=CLOSED 3=ERROR。"""
import json
import subprocess
import sys
import time
import urllib.request
import _cli
_cli.parse_args(prog="tools/strata-fallback-gate.py",
                description="strata-fallback-gate —— 兜底判据（判据2）：只在判据1（QWFN1004 的门禁）判 OPEN ")

window = int(sys.argv[1]) if len(sys.argv) > 1 else 300
try:
    m = json.load(urllib.request.urlopen("http://127.0.0.1:8080/metrics", timeout=6))
except Exception as e:
    print(f"FALLBACK ERROR: metrics unreachable: {e}")
    sys.exit(3)

pids = subprocess.run(["pgrep", "-f", "engine/strata --serve"], capture_output=True, text=True).stdout.split()
live = m.get("live") or {}
state = live.get("state")
times = [r.get("time") for r in (m.get("requests") or [])[:8] if r.get("time")]
idle = (time.time() - max(times)) if times else 99999
ok = (not state or state in ("idle", "")) and idle >= window and bool(pids)
print(f"FALLBACK {'OPEN' if ok else 'CLOSED'}  state={state!r} lastReqIdle={idle:.0f}s (need>={window}) pids={pids[:1]}")
sys.exit(0 if ok else 1)
