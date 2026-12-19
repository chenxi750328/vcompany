#!/usr/bin/env python3
"""Adversarial tests for cursor-agent.sh proxy route selection.

Runs the REAL script with a stub CURSOR_AGENT_BIN (no Cursor quota spent)
against deterministic mock proxies listening on 127.0.0.1:7890, which is the
second candidate in the script's own candidate list.

Usage: python3 tools/proxy-adversarial.py
"""
import os
import subprocess
import sys
import time

SCRIPT = "/home/cx/dptest/cursor-agent.sh"
STUB = "/tmp/proxy-test-stub.sh"
MOCK = "/home/cx/dptest/tools/proxy-mock.py"
PORT = 7890

import _cli
_cli.parse_args(prog="tools/proxy-adversarial.py",
                description="cursor-agent.sh 代理路由对抗测试（mock proxy 127.0.0.1:7890）")

with open(STUB, "w") as f:
    f.write("#!/usr/bin/env bash\n"
            "echo \"CHOSEN=${HTTPS_PROXY:-none}\"\n")
os.chmod(STUB, 0o755)

results = []


def check(name, cond, detail=""):
    results.append((name, cond, detail))
    print(("PASS " if cond else "FAIL ") + name + ("  -> " + str(detail) if detail else ""))


def run(env):
    e = dict(os.environ)
    e.update(env)
    e["CURSOR_AGENT_BIN"] = STUB
    e["CURSOR_PROXY_PROBE_URL"] = env.get("CURSOR_PROXY_PROBE_URL", "http://probe.local/")
    p = subprocess.run(["bash", SCRIPT, "hi"], env=e, capture_output=True, text=True, timeout=90)
    chosen = "none"
    for line in p.stdout.splitlines():
        if line.startswith("CHOSEN="):
            chosen = line.split("=", 1)[1]
    return chosen, p.stdout + p.stderr


def with_mock(mode, env, delay=None):
    args = [MOCK, str(PORT), mode]
    if delay is not None:
        args.append(str(delay))
    srv = subprocess.Popen(args)
    time.sleep(0.9)
    try:
        return run(env)
    finally:
        srv.terminate()


# P1: healthy proxy on the second candidate must be chosen
chosen, out = with_mock("healthy", {"CURSOR_PROXY_HOST": "127.0.0.2"})
check("P1 healthy proxy is chosen", chosen == f"http://127.0.0.1:{PORT}", chosen)

# P2: half-open proxy must NOT be chosen (the 2026-09-29 fix)
chosen, out = with_mock("halfopen", {"CURSOR_PROXY_HOST": "127.0.0.2"})
check("P2 half-open proxy falls back to direct", chosen == "none", chosen)

# P3: connection reset must not be chosen
chosen, out = with_mock("reset", {"CURSOR_PROXY_HOST": "127.0.0.2"})
check("P3 reset proxy falls back to direct", chosen == "none", chosen)

# P4: proxy answering 502 is not serving -> must not be chosen
chosen, out = with_mock("err502", {"CURSOR_PROXY_HOST": "127.0.0.2"})
check("P5 502-answering proxy falls back", chosen == "none", chosen)

# P5: explicit CURSOR_PROXY bypasses probing entirely
chosen, out = with_mock("halfopen", {"CURSOR_PROXY": f"http://127.0.0.1:{PORT}"})
check("P6 explicit CURSOR_PROXY skips probe", chosen == f"http://127.0.0.1:{PORT}", chosen)

# P6: first candidate dead, second healthy -> second must win
chosen, out = with_mock("healthy", {"CURSOR_PROXY_HOST": "127.0.0.2"})
check("P7 dead first candidate does not block the healthy one", chosen != "none", chosen)

# P7: slow-but-working proxy is currently rejected (the defect)
chosen, out = with_mock("slow", {"CURSOR_PROXY_HOST": "127.0.0.2"}, delay=6)
check("P8 slow(6s) proxy currently rejected (defect)", chosen == "none", chosen)

# P8: half-open probe must return within its own budget, not hang
t0 = time.time()
chosen, out = with_mock("halfopen", {"CURSOR_PROXY_HOST": "127.0.0.2"})
dt = time.time() - t0
check("P9 half-open probe bounded", dt < 12, f"{dt:.1f}s")

# P9: probe must not leave orphan curl processes
p = subprocess.run(["pgrep", "-c", "curl"], capture_output=True, text=True)
check("P10 no orphan curl after probe", int(p.stdout.strip() or 0) == 0, p.stdout.strip())

# P11: proxy that recovers on the 3rd attempt -> current code never retries
chosen, out = with_mock("flaky", {"CURSOR_PROXY_HOST": "127.0.0.2"})
check("P11 no retry: transient failure permanently falls back to direct", chosen == "none", chosen)

print(f"\n=== {sum(1 for r in results if r[1])}/{len(results)} passed ===")
bad = [r[0] for r in results if not r[1]]
if bad:
    print("FAIL:\n  " + "\n  ".join(bad))
