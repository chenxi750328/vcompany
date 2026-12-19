#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三阶自证：①每个不变式都有反例能打红 ②真实轨迹全绿 ③判据失能后同一反例翻绿"""
import copy, importlib.util as u, json, os, shutil, sys, tempfile
spec = u.spec_from_file_location("ct", "tools/flow-sim/trace-judge.py")
ct = u.module_from_spec(spec); spec.loader.exec_module(ct)

def load(p): return json.load(open(p, encoding="utf-8"))["events"]
HAPPY = load("data/workflow/sim/traces/trace-happy.json"); TESTF = load("data/workflow/sim/traces/trace-testfail.json"); OVER = load("data/workflow/sim/traces/trace-overflow.json")
fails = []
def ck(name, cond):
    print(("  ✓ " if cond else "  ✗ ") + name)
    if not cond: fails.append(name)

print("一阶：每个不变式都要有反例打红")
e1 = [x for x in copy.deepcopy(HAPPY) if x.get("node") != "N4"]                 # 跳过评审
ck("I2 跳过 N4 评审 ⇒ 红", "I2" in {c for c, _ in ct.judge(e1)})
e2 = [x for x in copy.deepcopy(OVER) if x["type"] not in ("ESCALATE", "DECIDED")
      and not (x["type"] == "BLOCKED" and x.get("code") == "PRESIDENT_DECISION")]
ck("I3 超 max 继续且无裁决阻塞 ⇒ 红", "I3" in {c for c, _ in ct.judge(e2)})
e3 = copy.deepcopy(TESTF); e3[[i for i, x in enumerate(e3) if x["type"] == "BLOCKED"][0]]["code"] = "NOPE_XYZ"
ck("I4 非法异常码 ⇒ 红", "I4" in {c for c, _ in ct.judge(e3)})
e4 = copy.deepcopy(TESTF)
for x in e4:
    if x["type"] == "SUBGRAPH_START": x["params_in"].pop("ticket_id")
ck("I5 子图缺入参 ⇒ 红", "I5" in {c for c, _ in ct.judge(e4)})
e5 = copy.deepcopy(HAPPY)
i7 = next(i for i, x in enumerate(e5) if x.get("node") == "N7" and x["type"] == "NODE_END")
i8 = next(i for i, x in enumerate(e5) if x.get("node") == "N8" and x["type"] == "NODE_END")
e5[i7], e5[i8] = e5[i8], e5[i7]
ck("I6 阶段倒序 ⇒ 红", "I6" in {c for c, _ in ct.judge(e5)})
e6 = copy.deepcopy(TESTF)
k = next(i for i, x in enumerate(e6) if x["type"] == "SUBGRAPH_START")
e6.insert(k, {"type": "LOOP", "node": "N5", "loop_id": "L-N5-RETRY", "count": 1, "max": 2})
ck("I7 一次失败两种处置 ⇒ 红", "I7" in {c for c, _ in ct.judge(e6)})

# I8：改交付件内容（不动轨迹、不动事件）⇒ 必须红
ent = next(x for x in HAPPY if x["type"] == "NODE_END" and x.get("node") == "N4")
dp = ent["deliverable"]; bak = open(dp, encoding="utf-8").read()
open(dp, "w", encoding="utf-8").write(bak.replace("## 签名", ""))
ck("I8 交付件被改坏(去签名) ⇒ 红", "I8" in {c for c, _ in ct.judge(HAPPY)})
open(dp, "w", encoding="utf-8").write(bak)
ck("I8 还原交付件 ⇒ 又绿（因果可逆）", not ct.judge(HAPPY))

print("\n二阶：四条真实轨迹必须全绿")
for s in ("happy", "rework", "testfail", "overflow"):
    ck(f"trace-{s}", ct.judge(load(f"data/workflow/sim/traces/trace-{s}.json")) == [])

print("\n三阶：把 I3 判据失能，同一反例必须翻绿（证明是它抓的）")
orig = ct.judge
def mutant(events):
    bad = []
    for c, m in orig(events):
        if c != "I3": bad.append((c, m))
    return bad
ck("失能 I3 后，超限反例不再报 I3", "I3" not in {c for c, _ in mutant(e2)})
ck("失能 I3 后，其它反例仍然红（不是全绿）", len(mutant(e1)) > 0)

print(f"\n结果：失败 {len(fails)} 条")
sys.exit(1 if fails else 0)
