#!/usr/bin/env python3
"""adv_property_conflict 三阶自证：同 subject 不同 predicate 不红；同 predicate 两个 object 必红。"""
import importlib.util
from pathlib import Path

p = Path(__file__).with_name("cog-adversarial-acceptance.py")
spec = importlib.util.spec_from_file_location("adv_prop", p)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

def run(rows):
    m.load_claims = lambda: rows
    return m.adv_property_conflict()

bad = run([
    {"subject": "s", "predicate": "p", "object": "a"},
    {"subject": "s", "predicate": "p", "object": "b"},
])
ok = run([
    {"subject": "s", "predicate": "p1", "object": "a"},
    {"subject": "s", "predicate": "p2", "object": "b"},
])
live = m.adv_property_conflict.__wrapped__ if hasattr(m.adv_property_conflict, "__wrapped__") else None
# 恢复真 load_claims 再跑现网
spec2 = importlib.util.spec_from_file_location("adv_live", p)
live_mod = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(live_mod)
live = live_mod.adv_property_conflict()

fail = 0
if bad["result"] != "FAIL":
    print("FAIL 一阶：同 predicate 两个 object 应红", bad); fail += 1
else:
    print("PASS 一阶：同 predicate 两个 object 为红")
if ok["result"] != "PASS":
    print("FAIL 二阶：不同 predicate 应绿", ok); fail += 1
else:
    print("PASS 二阶：同一 subject 的不同 predicate 为绿")
if live["result"] != "PASS":
    print("FAIL 现网", live); fail += 1
else:
    print("PASS 现网", live["evidence"])
raise SystemExit(fail)
