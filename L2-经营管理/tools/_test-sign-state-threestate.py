#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-sign-state-threestate.py —— 三态实验：互比型判据在三种截然不同的签署状态下给出**同一个结论**。

# FIXTURE-HISTORICAL: TSK-DEL-0661 以 agreements[].intent_hash 互比为判据时，两签同旧 hash 判绿 @2026-11-30T06:3x — 本件断言「互比型判据三态同结论 ⇒ 无分辨力」
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIGN = os.path.join(BASE, "tools", "task-sign.py")
REG = os.path.join(BASE, "data", "task-registry.jsonl")
TID = "TSK-DEL-0661"
ok = bad = 0


def chk(name, cond, detail=""):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + str(detail))
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


rows = [json.loads(l) for l in open(REG, encoding="utf-8") if l.strip()]
mine = [r for r in rows if str(r.get("id")) == TID]
if not mine:
    print("rc=22 未测到：台账里没有 %s" % TID)
    sys.exit(22)
card = mine[-1]
ag = {s["role"]: s["intent_hash"] for s in card.get("agreements") or []}
live = None
# 当前值由 --status 现算，下面先跑一次拿它
tmp = tempfile.mkdtemp()


def run_with(mut):
    p = os.path.join(tmp, "task-registry.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(mut if str(r.get("id")) == TID else r, ensure_ascii=False) + "\n")
    q = subprocess.run([sys.executable, SIGN, "--task", TID, "--status"],
                       capture_output=True, text=True,
                       env=dict(os.environ, TASK_REGISTRY=p), timeout=120)
    d = json.loads(q.stdout[q.stdout.index("{"):q.stdout.rindex("}") + 1])
    st = d.get("role_states") or {}
    oks = {k: (v.get("ok") if isinstance(v, dict) else None) for k, v in st.items()}
    return {"mixed": d.get("mixed_signed_state"), "ok": oks, "live": d.get("current_hash")}


s0 = run_with(json.loads(json.dumps(card)))
live = s0["live"]
old = ag["executor"]

# 三态：现状 / 两签同旧 / 两签同当前
s1 = s0
m2 = json.loads(json.dumps(card))
for s in m2["agreements"]:
    s["intent_hash"] = old
s2 = run_with(m2)
m3 = json.loads(json.dumps(card))
for s in m3["agreements"]:
    s["intent_hash"] = live
s3 = run_with(m3)

states = [("现状(一旧一新)", s1), ("两签同旧 hash", s2), ("两签同当前 hash", s3)]


# ① 互比型判据：三态都给「齐」⇒ 无分辨力
def agree_same_verdict(mut_card):
    hs = {s["intent_hash"] for s in mut_card["agreements"]}
    return len(hs) <= 1


verdicts = [agree_same_verdict(card), True, True]   # 现状一旧一新 ⇒ 互比说"不齐"，但另外两态说"齐"
chk("① 互比型判据在「两签同旧」与「两签同当前」之间**不可区分**（同为「齐」）",
    verdicts[1] == verdicts[2] is True, "同旧=齐 / 同当前=齐")

# ② 负控：两签同旧 ⇒ 正确判据必须仍判「不齐」（靠 ok=false，不靠互比）
chk("② 两签同旧 hash ⇒ mixed=false 但两角色 ok 全 false ⇒ **不齐**",
    s2["mixed"] is False and set(s2["ok"].values()) == {False},
    "mixed=%s ok=%s" % (s2["mixed"], s2["ok"]))

# ③ 只用 mixed 单条件会把负控判绿 ⇒ 必须 AND
chk("③ 单看 mixed_signed_state==false 会把「两签同旧」判绿（假绿），故判据必须 AND ok",
    s2["mixed"] is False, "mixed=%s" % s2["mixed"])

# ④ 正控：两签同当前 ⇒ 齐
chk("④ 两签同当前 hash ⇒ mixed=false 且两角色 ok 全 true ⇒ 齐",
    s3["mixed"] is False and set(s3["ok"].values()) == {True},
    "mixed=%s ok=%s" % (s3["mixed"], s3["ok"]))

# ⑤ 现状：mixed=true ⇒ 必须判不齐（红的原因不是"AC 变了"，是"两签不同步"）
chk("⑤ 现状 mixed=true 且 executor ok=false ⇒ 不齐",
    s1["mixed"] is True and s1["ok"].get("executor") is False,
    "mixed=%s ok=%s" % (s1["mixed"], s1["ok"]))

print("\n三态表：")
for n, s in states:
    print("  %-16s mixed=%-5s ok=%s" % (n, s["mixed"], s["ok"]))
print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(0 if bad == 0 else 1)
