import importlib.util, json, pathlib, unittest.mock as mock
import _cli
_cli.parse_args(prog="tools/health-watch.test.py",
                description="health-watch.test")

SRC = "/home/cx/dptest/tools/health-watch.py"
spec = importlib.util.spec_from_file_location("hw", SRC)
hw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hw)  # __name__ != "__main__" → main() 不自动执行

LEDGER = pathlib.Path("/tmp/hw-ledger.jsonl")
RECOVER = pathlib.Path("/tmp/hw-recover.jsonl")
HOLD = pathlib.Path("/tmp/hold-exists.conf")
NODROP = pathlib.Path("/tmp/no-such-hold.conf")

def reset():
    for p in (LEDGER, RECOVER):
        if p.exists():
            p.unlink()
    hw.LEDGER = LEDGER
    hw.RECOVER = RECOVER

calls = []
class R:
    def __init__(self, rc=0, out="active\n"):
        self.returncode, self.stdout, self.stderr = rc, out, ""
hw.subprocess.run = lambda cmd, **kw: (calls.append(" ".join(cmd)), R(0, "ok\n"))[1]
hw.get = lambda url, timeout=6.0: ({"status": "ok", "model": "x", "loaded": True}
                                   if url.endswith("/health") else {"in_flight": 0, "queued": 0, "timeouts": 0})

def summary():
    led = [json.loads(l) for l in LEDGER.read_text().splitlines()]
    return led, [d for d in led if d["kind"] == "summary"][-1]

def seed_down():
    with open(LEDGER, "a") as fh:
        fh.write(json.dumps({"ts": 0, "kind": "engine-down"}) + "\n")

def sh_active(cmd, timeout=30):
    calls.append(" ".join(cmd))
    return 0, "active"

# Case 1: 生产现状（hold drop-in 生效）→ 不探活/不重启/不告警，只记 engine-held
HOLD.write_text("[Service]\nExecStartPre=/bin/false\n")
reset()
with mock.patch.object(hw, "HOLD_DROPIN", HOLD), mock.patch.object(hw, "sh", sh_active):
    hw.main()
led, s = summary()
assert any(d.get("kind") == "engine-held" for d in led), "应记 engine-held"
assert not any(d.get("kind") == "engine-down" for d in led), "held 时不应记 engine-down"
assert not any("引擎" in p for p in s["problems"]), f"summary 不应含引擎问题: {s}"
assert not any("restart" in c for c in calls), "held 时不应有 systemctl restart"
print("case1 held→静默: PASS")

# Case 2: 无 hold + 引擎正常 → engine-ok
reset()
with mock.patch.object(hw, "HOLD_DROPIN", NODROP), mock.patch.object(hw, "sh", sh_active):
    hw.main()
led, s = summary()
assert any(d.get("kind") == "engine-ok" for d in led), "应记 engine-ok"
assert not any("引擎" in p for p in s["problems"]), f"{s}"
print("case2 无hold+引擎ok: PASS")

# Case 3: 无 hold + 引擎挂 + 重启失败 rc=1 → 如实报「重启失败」，不得谎报「已重启」
reset()
seed_down()
with mock.patch.object(hw, "HOLD_DROPIN", NODROP), \
     mock.patch.object(hw, "get", lambda url, timeout=6.0: ({"status": "down"} if url.endswith("/health") else {"in_flight": 0})), \
     mock.patch.object(hw, "sh", lambda cmd, timeout=30: (calls.append(" ".join(cmd)), (1, "Interactive authentication required") if "restart" in " ".join(cmd) else (0, "active"))[1]):
    hw.main()
led, s = summary()
assert any("重启 strata.service 失败" in p for p in s["problems"]), f"应报重启失败: {s}"
assert not any("已重启" in a for a in s["actions"]), f"rc=1 不得声称已重启: {s}"
rec = [json.loads(l) for l in RECOVER.read_text().splitlines()]
assert rec and rec[0]["rc"] == 1, "recover 台账应留痕 rc=1"
print("case3 重启失败→如实报: PASS")

# Case 4: 无 hold + 引擎挂 + 重启成功 rc=0 → 才报「已重启」
reset()
seed_down()
with mock.patch.object(hw, "HOLD_DROPIN", NODROP), \
     mock.patch.object(hw, "get", lambda url, timeout=6.0: ({"status": "down"} if url.endswith("/health") else {"in_flight": 0})), \
     mock.patch.object(hw, "sh", lambda cmd, timeout=30: (calls.append(" ".join(cmd)), (0, "ok") if "restart" in " ".join(cmd) else (0, "active"))[1]):
    hw.main()
led, s = summary()
assert any("已重启" in a for a in s["actions"]), f"rc=0 应报已重启: {s}"
print("case4 重启成功→报已重启: PASS")

# Case 5: held 行打断连续失败计数（恢复监控后从头累计）
with open(LEDGER, "w") as fh:
    fh.write(json.dumps({"ts": 0, "kind": "engine-down"}) + "\n")
    fh.write(json.dumps({"ts": 1, "kind": "engine-held"}) + "\n")
assert hw.engine_fail_streak() == 0, "engine-held 应打断 streak"
print("case5 held打断streak: PASS")

print("ALL PASS")
