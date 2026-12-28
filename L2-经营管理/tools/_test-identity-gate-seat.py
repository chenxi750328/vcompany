#!/usr/bin/env python3
"""TSK-DEL-0538 判据：identity-gate 的 ag_id 必须按席位，不得硬编码。

陈克劳 2026-11-25 双轨取证（DEFECT-3）：
  代码级 identity-gate.py:103 写死 chenxiaojiu.agnet.yaml
  ⇒ L125 identity=agnet["L2_role"]["identity"]、L144 ag_id 同源
  ⇒ 无论哪个会话跑，AG 行恒为陈小九/总裁个人助理席。
  行为级：他在自己会话实跑，clone_id=chenkelao 对、ag_id=chenxiaojiu 错。

修法：ag_id 取 clone["seat"]（30/30 齐全），画像字段按 seat 找 agnet.yaml，
找不到 ⇒ 空 + 原因，**绝不回退到别的席位**。

用法：python3 tools/_test-identity-gate-seat.py   （rc=0 全绿）
"""
import json, os, subprocess, sys

ROOT = "/home/cx/dptest"
GATE = os.path.join(ROOT, "tools", "identity-gate.py")
CLONES = json.load(open(os.path.join(ROOT, "config/agnet/clones.json"), encoding="utf-8"))

fails = 0
def chk(name, ok, got=""):
    global fails
    print(("  PASS  " if ok else "  FAIL  ") + name + ("" if ok else "  got=%r" % (got,)))
    if not ok: fails += 1

def run(sid):
    r = subprocess.run([sys.executable, GATE, "--session", sid, "--json"],
                       capture_output=True, text=True, cwd=ROOT)
    if r.returncode != 0:
        return None
    return json.loads(r.stdout)

def pick(seat):
    """按 seat 取一个带 sid 的 clone。**不按 agnet.yaml 有无过滤** —— 那正是本单
    要判的变量，判据里先按它筛会把自己的结论筛掉（陈克劳 16:1x 的原话：
    『判据把要判的东西静默排除，再拿"没找到"当结论』）。"""
    for cl in CLONES.get("clones", []):
        if cl.get("seat") != seat:
            continue
        sid = cl.get("sid_current") or cl.get("session_id")
        if sid:
            return cl, sid
    return None, None

# T1 对照根因：任意非陈小九席位，ag_id 必须等于它自己的 seat
cl, sid = pick("chenkelao")
if cl:
    d = run(sid)
    chk("T1 chenkelao 会话 ag_id == chenkelao（修前恒为 chenxiaojiu）",
        d and d.get("ag_id") == "chenkelao", d and d.get("ag_id"))
    # T1b 画像也要是本人的，不是陈小九的
    chk("T1b chenkelao 的 name 不得是「陈小九」（画像也按席位取）",
        d and d.get("name") == "陈克劳", d and d.get("name"))
else:
    chk("T1 chenkelao 会话取样", False, "clones.json 里找不到带 sid 的 chenkelao")

# T2 无 agnet.yaml 的席位：ag_id 仍要对，画像必须空 + missing，不许回退
cl2, sid2 = pick("chenzhengqi")
if cl2:
    d2 = run(sid2)
    chk("T2 chenzhengqi（无 agnet.yaml）ag_id 仍 == chenzhengqi",
        d2 and d2.get("ag_id") == "chenzhengqi", d2 and d2.get("ag_id"))
    chk("T3 无 agnet.yaml 时 agnet=missing 且 name 为空（不静默回退到陈小九）",
        d2 and d2.get("agnet_yaml") == "missing" and d2.get("name") == "",
        d2 and (d2.get("agnet_yaml"), d2.get("name")))
else:
    chk("T2 chenzhengqi 会话取样", False, "找不到")

# T4 反例（证明判据有区分力）：模拟修前逻辑，必须红
def old_logic(seat):
    """修前：ag_id 恒取写死的 chenxiaojiu.agnet.yaml"""
    ap = os.path.join(ROOT, "config/agnet/chenxiaojiu.agnet.yaml")
    try:
        import yaml
        return yaml.safe_load(open(ap, encoding="utf-8"))["L2_role"]["identity"]["ag_id"]
    except Exception:
        return None
o = old_logic("chenkelao")
chk("T4 对照：修前逻辑对 chenkelao 确实返回 chenxiaojiu ⇒ 判据有区分力",
    o == "chenxiaojiu", o)

print(("\n 全部通过" if fails == 0 else "\n %d 条失败" % fails))
sys.exit(1 if fails else 0)
