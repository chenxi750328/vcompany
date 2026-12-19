#!/usr/bin/env python3
"""探针新鲜度判据测试（VP 2026-11-24 04:2x 批：常驻 ≤2 分钟 + 无记录=红）。

判据三向：
  N1 台账为空 / 不存在 ⇒ **红**（今晚 23:00–00:30 的真实形态，旧口径会读成绿）
  N2 最新记录过期 > 120s ⇒ 红
  N3 新鲜 + timer active ⇒ 绿
用法：python3 tools/_test-infra-health-probe.py
"""
import importlib.util
import json
import os
import sys
import tempfile
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s %s" % (name, detail))
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, detail))


def load(ledger, timer="llama-8093-liveness.timer"):
    os.environ["INFRA_HEALTH_PROBE_LEDGER"] = ledger
    os.environ["INFRA_HEALTH_PROBE_TIMER"] = timer
    spec = importlib.util.spec_from_file_location("ih", os.path.join(BASE, "tools", "infra-health.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tmp = tempfile.mkdtemp(prefix="probe-test-")
led = os.path.join(tmp, "llama-8093-probe.jsonl")

print("【N1】无记录 = 红（本轮最重要的一条）")
mod = load(os.path.join(tmp, "not-exist.jsonl"))
st, mt, iss = mod.check_probe()
check("N1a 台账不存在 ⇒ bad", st == "bad", "status=%s" % st)
open(led, "w").close()
mod = load(led)
st, mt, iss = mod.check_probe()
check("N1b 台账 0 字节 ⇒ bad（不许当绿）", st == "bad", "status=%s %s" % (st, iss[:1]))

print("【N2】过期 = 红")
with open(led, "w", encoding="utf-8") as f:
    f.write(json.dumps({"ts": time.time() - 600, "verdict": "OK"}) + "\n")
mod = load(led)
st, mt, iss = mod.check_probe()
check("N2a 最新记录 600s 前 ⇒ bad", st == "bad", "status=%s" % st)
check("N2b 报出年龄与阈值", "600" in " ".join(iss) or "过期" in " ".join(iss), str(iss[:1]))

print("【N3】新鲜 + timer active = 绿")
with open(led, "w", encoding="utf-8") as f:
    f.write(json.dumps({"ts": time.time() - 5, "verdict": "OK"}) + "\n")
    f.write(json.dumps({"ts": time.time() - 3, "verdict": "SLOW"}) + "\n")
mod = load(led)
st, mt, iss = mod.check_probe()
check("N3a 新鲜 ⇒ ok", st == "ok", "status=%s age=%s" % (st, mt.get("age_sec")))

print("【N4】timer 掉了 ⇒ 红（防「上一行还很新但探针已死」）")
with open(led, "w", encoding="utf-8") as f:
    f.write(json.dumps({"ts": time.time() - 5, "verdict": "OK"}) + "\n")
mod = load(led, timer="llama-8093-liveness-definitely-not-exist.timer")
st, mt, iss = mod.check_probe()
check("N4a timer 非 active ⇒ bad", st == "bad", "status=%s" % st)

print("\n结果：%s（通过 %d / 失败 %d）" % ("全部通过" if FAIL == 0 else "有失败", OK, FAIL))
sys.exit(1 if FAIL else 0)
