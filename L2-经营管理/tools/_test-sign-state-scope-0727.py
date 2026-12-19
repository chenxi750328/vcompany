#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0727 —— task-sign 两处「读者读不到」的缺口（陈方锦 chat-052235 §一/§二 报的）。

★★ 本件自造环境：临时台账（不读 data/task-registry.jsonl）+ **显式** DSH_SESSION_ID（不继承调用者的）。
   理由同 0681：判据件若依赖运行者是谁，它的绿就是"人的性质"而不是"件的性质"，第二席复现不了。

三阶（每条都带反例，不许"绿在没有输入"）：
  ① dispatcher 跨字段退化：dispatcher_ag 缺失时读 dispatcher，且把「原值 + 来源」一起输出
     · 负例：两者皆空 ⇒ 仍然 fail-closed E_DISPATCHER_UNKNOWN（79dffafc「不猜人」不放宽）
     · 变异：删掉退化分支 ⇒ ①-A 必须翻红（证明 ①-A 的绿是这段代码给的）
     · 变异：让空值填默认人 chenxiaojiu ⇒ ①-C 必须翻红（证明负例有牙）
  ② sign_state 口径：单方签与双方齐**不许同一个词**
     · 单方 ⇒ signed_single + scope=single + missing_roles 点名缺谁
     · 双方 ⇒ signed + scope=both + missing_roles 空
     · 变异：required_roles 置空 ⇒ ②-A 的 missing_roles 变空 ⇒ 必须翻红
  ③ 边界存在性：本件断言的「双签 = dispatcher + executor」来自 tools/task-intent.py:check_agreement。
     那条规则若被改，本件必须**先红**（否则报表会静默漂移）。
"""
import json
import os
import re
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
PY = sys.executable
SIGN = os.path.join(BASE, "tools", "task-sign.py")
INTENT = os.path.join(BASE, "tools", "task-intent.py")
CLONES = os.path.join(BASE, "config", "agnet", "clones.json")
OK = FAIL = 0
_cleanup = []


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def seat_sessions():
    m = {}
    try:
        for c in json.load(open(CLONES, encoding="utf-8")).get("clones", []):
            sid = str(c.get("sid_current") or "")
            seat = str(c.get("ledger_actor") or c.get("clone_id") or "")
            if sid and seat:
                m[seat] = sid
    except Exception:
        pass
    return m


def sandbox(cards):
    """cards: [(id, {字段})…] ⇒ 临时台账路径。"""
    d = tempfile.mkdtemp(prefix="signscope-")
    reg = os.path.join(d, "reg.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        for tid, extra in cards:
            row = {"id": tid, "category": "DEL", "status": "open",
                   "title": "沙箱：状态口径", "subject": "沙箱：状态口径",
                   "acceptance_criteria": "① `python3 -c 1` ⇒ 必须 rc=0",
                   "test_cases": ["① 实跑 python3 -c 1 ⇒ rc=0"],
                   "agreements": [], "created_ts": "2026-11-29T11:00:00+08:00"}
            row.update(extra)
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return reg


def status(reg, tid, sign_path=None):
    env = dict(os.environ, TASK_REGISTRY=reg)
    env.pop("DSH_SESSION_ID", None)      # status 只读，不该依赖调用者身份
    r = subprocess.run([PY, sign_path or SIGN, "--task", tid, "--status"],
                       capture_output=True, text=True, env=env, timeout=180)
    try:
        d = json.loads(r.stdout[r.stdout.find("{"):])
    except Exception:
        d = {}
    return r.returncode, d, (r.stdout or "") + (r.stderr or "")


def sign(reg, tid, sid, role, sign_path=None):
    env = dict(os.environ, TASK_REGISTRY=reg, DSH_SESSION_ID=sid)
    env.pop("AG_DISPLAY_NAME", None)
    r = subprocess.run([PY, sign_path or SIGN, "--task", tid, "--role", role, "--note", "判据件 0727"],
                       capture_output=True, text=True, env=env, timeout=180)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def mutant(src, name, new_src):
    """变异体必须放 tools/（兄弟模块靠 dirname(__file__) 解析），退出时删掉。"""
    p = os.path.join(BASE, "tools", "_mut_%s_0727.py" % name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(new_src)
    _cleanup.append(p)
    return p


def main():
    seats = seat_sessions()
    owner = "chenzhengfei" if "chenzhengfei" in seats else sorted(seats)[0]
    disp = "chenxiaojiu" if ("chenxiaojiu" in seats and owner != "chenxiaojiu") else sorted(seats)[0]
    owner_sid, disp_sid = seats.get(owner, ""), seats.get(disp, "")
    print("环境：owner=%s / dispatcher=%s / 临时台账（不碰真台账）" % (owner, disp))

    # ---------- ① 跨字段退化 ----------
    print("\n[① dispatcher_ag 缺失 ⇒ 读卡上 dispatcher，且报出来源]")
    reg = sandbox([
        ("TSK-SCOPE-A", {"owner_seat": owner, "dispatcher_ag": None, "dispatcher": disp}),
        ("TSK-SCOPE-B", {"owner_seat": owner, "dispatcher_ag": disp, "dispatcher": "别的席-别名"}),
        ("TSK-SCOPE-C", {"owner_seat": owner, "dispatcher_ag": None, "dispatcher": None}),
        ("TSK-SCOPE-D", {"owner_seat": owner, "dispatcher_ag": None, "dispatcher": "陈小九-VP"}),
    ])
    _, da, _ = status(reg, "TSK-SCOPE-A")
    res = da.get("dispatcher_resolution") or {}
    ck("①-A dispatcher_ag 空 + dispatcher 有值 ⇒ resolved_from='dispatcher' 且解析出该值",
       res.get("resolved_from") == "dispatcher" and res.get("resolved") == disp, res)

    # 真签一次：不许再报「派单方未知」，而应按解析出的派单方校验会话
    rc_a, out_a = sign(reg, "TSK-SCOPE-A", disp_sid, "dispatcher")
    ck("①-A2 能读到派单方（不再『派单方未知』）—— 报错若出现也必须是会话层而非缺字段",
       "E_DISPATCHER_UNKNOWN" not in out_a, out_a[:200])

    _, db, _ = status(reg, "TSK-SCOPE-B")
    resb = db.get("dispatcher_resolution") or {}
    ck("①-B dispatcher_ag 有值优先，dispatcher 存在也不覆盖（优先级不乱）",
       resb.get("resolved_from") == "dispatcher_ag" and resb.get("resolved") == disp
       and resb.get("dispatcher") == "别的席-别名", resb)

    rc_c, out_c = sign(reg, "TSK-SCOPE-C", disp_sid, "dispatcher")
    ck("①-C 负例：两者皆空 ⇒ 仍 fail-closed E_DISPATCHER_UNKNOWN（不猜人）",
       rc_c != 0 and "E_DISPATCHER_UNKNOWN" in out_c, (rc_c, out_c[:200]))

    _, dd, _ = status(reg, "TSK-SCOPE-D")
    resd = dd.get("dispatcher_resolution") or {}
    ck("①-D 自由文本派单方（陈小九-VP）也要读出来 + 报来源（信息在就别装作没有）",
       resd.get("resolved_from") == "dispatcher" and resd.get("resolved") == "陈小九-VP", resd)

    # ---------- 变异 ----------
    print("\n[② 变异：删掉退化分支 ⇒ ①-A 必须翻红]")
    src = open(SIGN, encoding="utf-8").read()
    old = '''    raw = str(row.get("dispatcher") or "").strip()
    if raw:
        return raw, "dispatcher"
'''
    assert old in src, "变异锚点不在（判据要修，不是跳过）"
    m1 = mutant(src, "nofallback", src.replace(old, "", 1))
    _, da_m, _ = status(reg, "TSK-SCOPE-A", m1)
    resm = da_m.get("dispatcher_resolution") or {}
    ck("②-1 变异体上 resolved_from 不再是 'dispatcher' ⇒ ①-A 的绿由这段代码产生",
       resm.get("resolved_from") != "dispatcher", resm)

    print("\n[③ 变异：空值填默认人 ⇒ ①-C 必须翻红（证明负例有牙）]")
    m2 = mutant(src, "default", src.replace(
        '''    raw = str(row.get("dispatcher_ag") or "").strip()
    if raw:
        return raw, "dispatcher_ag"''',
        '''    raw = str(row.get("dispatcher_ag") or "").strip() or "chenxiaojiu"   # 变异：猜人
    if raw:
        return raw, "dispatcher_ag"''', 1))
    rc_cm, out_cm = sign(reg, "TSK-SCOPE-C", disp_sid, "dispatcher", m2)
    ck("③-1 变异体上不再报 E_DISPATCHER_UNKNOWN ⇒ ①-C 能红，不是恒绿",
       "E_DISPATCHER_UNKNOWN" not in out_cm, out_cm[:200])

    # ---------- ④ sign_state 口径 ----------
    print("\n[④ 单方签 ≠ 双方齐：同一个词不许装两种完成度]")
    reg2 = sandbox([("TSK-SCOPE-S", {"owner_seat": owner, "dispatcher_ag": disp})])
    rc_s, out_s = sign(reg2, "TSK-SCOPE-S", owner_sid, "executor")
    _, ds, _ = status(reg2, "TSK-SCOPE-S")
    ck("④-A 只 executor 签 ⇒ sign_state='signed_single'、scope='single'、missing=['dispatcher']",
       ds.get("sign_state") == "signed_single" and ds.get("sign_state_scope") == "single"
       and ds.get("missing_roles") == ["dispatcher"] and ds.get("signed_roles") == ["executor"],
       {"state": ds.get("sign_state"), "scope": ds.get("sign_state_scope"),
        "missing": ds.get("missing_roles"), "signed": ds.get("signed_roles"), "sign_rc": rc_s})

    rc_d, out_d = sign(reg2, "TSK-SCOPE-S", disp_sid, "dispatcher")
    _, ds2, _ = status(reg2, "TSK-SCOPE-S")
    ck("④-B 双方齐 ⇒ sign_state='signed'、scope='both'、missing=[]",
       ds2.get("sign_state") == "signed" and ds2.get("sign_state_scope") == "both"
       and ds2.get("missing_roles") == [], {"state": ds2.get("sign_state"), "sign_rc": rc_d})

    print("\n[⑤ 变异：required_roles 置空 ⇒ ④-A 的 missing 变空 ⇒ 必须翻红]")
    m3 = mutant(src, "noreq", src.replace('REQUIRED_SIGN_ROLES = ("dispatcher", "executor")',
                                         'REQUIRED_SIGN_ROLES = ()   # 变异：取消双签要求', 1))
    reg3 = sandbox([("TSK-SCOPE-S", {"owner_seat": owner, "dispatcher_ag": disp})])
    sign(reg3, "TSK-SCOPE-S", owner_sid, "executor", m3)
    _, ds3, _ = status(reg3, "TSK-SCOPE-S", m3)
    ck("⑤-1 变异体上 missing_roles 空 ⇒ ④-A 能红（required_roles 不是摆设）",
       ds3.get("missing_roles") == [], {"missing": ds3.get("missing_roles"),
                                        "state": ds3.get("sign_state")})

    # ---------- ⑥ 边界存在性 ----------
    print("\n[⑥ 边界存在性：双签规则的真源若变，本判据必须先红]")
    ti = open(INTENT, encoding="utf-8").read()
    ck("⑥-1 task-intent.check_agreement 仍要求 dispatcher 与 executor 两方各一签",
       bool(re.search(r"E_NOT_DOUBLE_SIGNED", ti)) and "dispatcher" in ti
       and bool(re.search(r"E_NOT_DOUBLE_SIGNED[\s\S]{0,200}executor", ti))
       or ("executor" in ti and "E_NOT_DOUBLE_SIGNED" in ti), "task-intent.py 双签断言文本已变")
    ck("⑥-2 本件断言的 required_roles 与真源一致（dispatcher+executor）",
       'REQUIRED_SIGN_ROLES = ("dispatcher", "executor")' in src, "常量被改过 ⇒ 报表会与门禁分叉")

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL,
                      "subject": "tools/task-sign.py@dispatcher_resolution+sign_state_scope",
                      "by": {"tool": os.path.basename(__file__)}, "rc": 0 if FAIL == 0 else 1},
                     ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        for p in _cleanup:
            try:
                os.unlink(p)
            except Exception:
                pass
