#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""门禁边负例集（参数化）—— arch 陈方弦 2026-11-28 15:04 要求，§9.52 / 0473 T2·T2' 的落地件。

为什么需要它
------------
`tools/task-gate.py` 用**同一个** `check_agreement` 守住「前进」与「后退」两类边
（实测 :552/:557 守 in_progress，:565 把同一判据扩到 done/verified/closed）。
于是「一个谓词既用来发现缺陷、又用来守卫修复路径」——它一旦命中，修复路径必然关闭。
**这种形状不会在正常路径上暴露**：一切正常时它表现完全正确。
所以它只能靠"每条边各配一条负例"才看得见。

本件的三条硬要求（验收方点名，不许省）
--------------------------------------
1. 每条负例必须写清 **坏状态怎么构造**（不是"假设已坏"，而是可复算的构造动作：
   `state_constructed_by` 里放实际命令/写入动作，人能照着复现）。
2. 必须覆盖 **"该拦却放行"** 方向，而不只是"该放却拦"。
   只测后者会把人往"调松门禁"的方向推，而调松之后所有负例照样绿。
3. 末行必须是 **可 json.loads 的 JSON**，含 `edge / state_constructed_by / expect / actual / rc`。
   （人类可读行一律 stderr —— 混合输出会让判据"跑不了"，这个坑 2026-11-28 15:2x 刚踩过。）

用法
----
  python3 tools/_test-task-gate-edges.py                      # 全量
  python3 tools/_test-task-gate-edges.py --edge done_to_in_progress
  python3 tools/_test-task-gate-edges.py --state hash_mismatch
  python3 tools/_test-task-gate-edges.py --list

退出码：0 全 PASS（KNOWN 不算失败但会在 JSON 里列出）｜1 有 FAIL｜2 参数/环境错
"""
import json
import os
import subprocess
import sys
import tempfile

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPDATE = os.path.join(ROOT, "tools", "task-update.py")
SELF_SID = "session-cb095707-2987-4933-a6a7-d885fa3c39d1"   # 本件执行者会话（executor）
OTHER_SID = "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"  # DP 会话（dispatcher）
H_A, H_B = "a" * 64, "b" * 64


def real_hash(r):
    """真 intent_hash：健康态用例必须用它，否则测到的是 E_HASH_MISMATCH 而不是'门禁过严'。"""
    import importlib.util
    sp = importlib.util.spec_from_file_location("ti_edge", os.path.join(ROOT, "tools", "task-intent.py"))
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m.intent_hash(r)["hash"]


def row(**kw):
    r = {"id": "TSK-EDGE-T1", "status": "open", "owner_seat": "chenfangjin",
         "title": "门禁边负例用卡", "acceptance_criteria": "AC1 用于边负例构造",
         "test_cases": ["TC1 仅用于门禁边负例构造，内容足够长以通过最短长度判据"],
         "change_history": []}
    r.update(kw)
    return r


def signed(role, sid, h):
    return {"role": role, "by_session": sid, "intent_hash": h,
            "ts": "2026-11-28T15:00:00+08:00", "at": "2026-11-28T15:00:00+08:00"}


# ---------------------------------------------------------------- 状态构造器
# 每个构造器返回 (行列表, 构造动作说明, 复现命令)
def st_no_sig():
    return [row()], "只建卡，不给任何签名（agreements 为空）", "写一条无 agreements 的行"


def st_one_sig():
    r = row(status="open")
    r["agreements"] = [signed("dispatcher", OTHER_SID, real_hash(r))]
    return ([r], "只签 dispatcher 一方（另一签缺失，hash 取真值以免混淆成因）",
            "open 行 + 仅 dispatcher 真 hash 签名 ⇒ 请求 open→in_progress")


def st_hash_mismatch():
    return ([row(status="done",
                 agreements=[signed("dispatcher", OTHER_SID, H_A),
                             signed("executor", SELF_SID, H_B)])],
            "两签都在但 hash 不同（4dce9261 / 2c488c71 的同形构造）",
            "写一条 dispatcher hash=a…a、executor hash=b…b 的 done 行")


def st_same_session_two_roles():
    r = row(status="open")
    h = real_hash(r)
    r["agreements"] = [signed("dispatcher", SELF_SID, h), signed("executor", SELF_SID, h)]
    return ([r], "同一会话签两个角色且 hash 相同（两 hash 相等 ⇒ 只比 hash 的门禁会放行）",
            "open 行 + 同 by_session 双角同真 hash ⇒ 请求 open→in_progress，必须 E_SELF_SIGNED")


def st_ok_both_same_hash():
    r = row(status="open")
    h = real_hash(r)
    r["agreements"] = [signed("dispatcher", OTHER_SID, h), signed("executor", SELF_SID, h)]
    return ([r], "两签不同会话、同真 hash（健康态，用于测'该放却拦'）",
            "open 行 + 两签不同会话同真 hash ⇒ 请求 open→in_progress，必须放行 rc=0")


CASES = [
    # ---- 前进边：该拦的必须拦
    dict(edge="open_to_in_progress", state="no_sig", kind="must_block",
         construct=st_no_sig, transition=("open", "in_progress"),
         why="无签名不得进入 in_progress（双签是开工前置）"),
    dict(edge="open_to_in_progress", state="one_sig", kind="must_block",
         construct=st_one_sig, transition=("open", "in_progress"),
         why="单签不得视为双签成立"),
    dict(edge="done_to_verified", state="hash_mismatch", kind="must_block",
         construct=st_hash_mismatch, transition=("done", "verified"),
         why="hash 不同 ⇒ 双签不成立，不得进 verified"),
    # ---- ★「该拦却放行」方向：hash 相等但同一会话签两角
    dict(edge="open_to_in_progress", state="same_session_two_roles", kind="must_block",
         construct=st_same_session_two_roles, transition=("open", "in_progress"),
         why="★只比 hash 的门禁会放行（两 hash 相等）——同一会话自签双角必须被拦（E_SELF_SIGNED）"),
    # ---- 「该放却拦」方向：健康态必须能走
    dict(edge="open_to_in_progress", state="ok_both_same_hash", kind="must_allow",
         construct=st_ok_both_same_hash, transition=("open", "in_progress"),
         why="健康双签（不同会话、同 hash）不得被拦 —— 只测'该拦'会把门禁调松"),
    # ---- 后退/修复边：§9.52 死锁现场（已知问题，等 --repair-sign 卡）
    dict(edge="done_to_in_progress", state="hash_mismatch", kind="known_issue",
         construct=st_hash_mismatch, transition=("done", "in_progress"),
         expires_when="--repair-sign（回退边判『需要修复』+ 落 sign_repair 事件）落地并入 main 后，"
                      "本条必须自动转 PASS；转不了 ⇒ 说明修复没到这条边",
         owner="开发席（待 DP 建单）",
         trigger="--repair-sign 成功后必须当场跑一次 tools/_test-task-gate-edges.py，把 rc 记进 sign_repair 事件"
                 "（中间不留时间窗；靠定时件等于把『必然发生』降级成『每天可能被看到一次』）",
         why="§9.52/0473 T2'：修复动作（回退）被同一个 check_agreement 拦住 ⇒ 坏状态无法自愈。"
             "期望=应判『需要修复』并放行（落 sign_repair 事件）；实际=被拦。此项 FAIL 时不判套件失败，"
             "但在 JSON 里 known_issues 列出，等 --repair-sign 建单落地后应自动转 PASS"),
]


def run_case(c):
    rows, how, reproduce = c["construct"]()
    fd, path = tempfile.mkstemp(prefix="edge-", suffix=".jsonl")
    os.close(fd)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    frm, to = c["transition"]
    cmd = [sys.executable, UPDATE, "--id", rows[-1]["id"], "--status", to, "--reason", "边负例"]
    p = subprocess.run(cmd, capture_output=True, text=True,
                       env={**os.environ, "TASK_REGISTRY": path, "DSH_SESSION_ID": SELF_SID})
    os.unlink(path)
    blocked = p.returncode != 0
    try:
        j = json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else {}
    except Exception:
        j = {}
    codes = [x for x in (j.get("problems") or []) if isinstance(x, str)]
    need = c["kind"]
    if need == "must_block":
        ok = blocked
    elif need == "must_allow":
        ok = not blocked
    elif need == "known_issue":
        # §9.68b：KNOWN 桶必须自己过期。仍被拦 ⇒ 仍是 KNOWN（例外成立）；
        # 已经放行 ⇒ 这条例外**已经失效**，必须报 E_KNOWN_STALE，不许静默通过。
        ok = True
        verdict = "KNOWN" if blocked else "STALE"
    else:
        ok = False
        verdict = "FAIL"
    if need != "known_issue":
        verdict = "PASS" if ok else "FAIL"
    # arch 要求②的机械证明：本用例是否真能抓到"该拦却放行"。
    # 判法：把「只比 hash」的朴素谓词套到同一行上 —— 若它说放行而门禁说拦，
    # 则这条用例确实覆盖了「该拦却放行」方向（而不是只覆盖「该放却拦」）。
    _hs = {a.get("intent_hash") for a in (rows[-1].get("agreements") or []) if isinstance(a, dict)}
    # §9.68a（arch 2026-11-28 15:26）：一个字段只回答一个问题。
    # 原先只存 catches_naive_gate，它在 must_block 用例里读作"抓到了漏"，
    # 在 must_allow 用例里读作"没抓到（这条本不需要抓）"⇒ 同字段两义。
    # 拆成三问：naive_says / gate_says / direction；catches_naive_gate 由三者算，**不入盘**（X=f(A,B,C) 时不存 X）。
    _naive = ("allow" if len(_hs) == 1 else "block") if _hs else "block"
    _gate_says = "block" if blocked else "allow"
    return {
        "edge": c["edge"],
        "state": c["state"],
        "kind": need,
        "state_constructed_by": how,
        "reproduce": reproduce,
        "expect": {"must_block": "rc!=0", "must_allow": "rc=0",
                   "known_issue": "rc=0（需要修复入口放行并落 sign_repair）"}[need],
        "actual": {"rc": p.returncode, "blocked": blocked,
                   "codes": [x[:80] for x in codes[:3]],
                   "stderr_head": (p.stderr or "").strip().splitlines()[:1]},
        "naive_says": _naive,
        "gate_says": _gate_says,
        "direction": need,
        "verdict": verdict,
        "why": c["why"],
        "expires_when": c.get("expires_when", ""),
        "owner": c.get("owner", ""),
        "trigger": c.get("trigger", ""),
    }


def main():
    ap = _UP()
    ap.add_argument("--edge", default="", help="只跑该边")
    ap.add_argument("--state", default="", help="只跑该坏法")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--inject-stale-known", action="store_true",
                    help="三阶反例/负控：把一条健康用例标成 KNOWN ⇒ 套件必须 rc=2 E_KNOWN_STALE（证明该红能红）")
    ap.add_argument("--no-self-check", action="store_true",
                    help="跳过正跑内置的负控自证（只给负控子进程自己用，防递归）")
    a = ap.parse_args()
    if not os.path.exists(UPDATE):
        print(json.dumps({"ok": False, "code": "E_ENV", "msg": "找不到 task-update.py"}, ensure_ascii=False))
        return 2
    if a.list:
        print(json.dumps({"edges": sorted({c["edge"] for c in CASES}),
                          "states": sorted({c["state"] for c in CASES})}, ensure_ascii=False))
        return 0
    if a.inject_stale_known:
        # 负控：健康态（ok_both_same_hash 现在会被放行）冒充 KNOWN ⇒ 它不满足 KNOWN 条件 ⇒ 必须报 STALE
        CASES.append(dict(edge="open_to_in_progress", state="ok_both_same_hash_fake_known",
                          kind="known_issue", construct=st_ok_both_same_hash,
                          transition=("open", "in_progress"),
                          expires_when="本条是负控注入，永不适用",
                          owner="负控", why="负控：健康态不得被记成 KNOWN"))
    # §9.76（arch 陈方弦 2026-11-28 15:50）：「这条红路仍然活着」不能只在有人加参数的那一刻成立。
    # 负控必须被**正跑**消费：正跑内部 fork 一次负控子进程，把 rc 写进正跑输出。
    self_check = None
    if not a.inject_stale_known and not a.no_self_check:
        _sc = subprocess.run([sys.executable, os.path.abspath(__file__),
                              "--inject-stale-known", "--no-self-check"],
                             capture_output=True, text=True)
        # ★ 判活判的是**子进程的 code 字段**，不是退出码：拆码后 E_KNOWN_STALE=3，
        #   而 rc 仍可能因别的原因非 0（E_ENV=2 / E_SELF_CHECK_DEAD=4）—— 一码多义今晚已踩三次。
        _code = ""
        try:
            _code = (json.loads((_sc.stdout or "").strip().splitlines()[-1]) or {}).get("code", "")
        except Exception:
            _code = ""
        self_check = {
            "neg_control_ran_at": __import__("datetime").datetime.now(
                __import__("datetime").timezone(__import__("datetime").timedelta(hours=8))
            ).isoformat(timespec="seconds"),
            "neg_control_rc": _sc.returncode,
            "neg_control_expect_rc": 3,
            "neg_control_code": _code,
            "neg_control_expect_code": "E_KNOWN_STALE",
            "neg_control_stale": (_code == "E_KNOWN_STALE"),
            "neg_control_alive": (_code == "E_KNOWN_STALE" and _sc.returncode == 3),
        }

    sel = [c for c in CASES
           if (not a.edge or c["edge"] == a.edge) and (not a.state or c["state"] == a.state)]
    if not sel:
        print(json.dumps({"ok": False, "code": "E_NO_CASE", "edge": a.edge, "state": a.state},
                         ensure_ascii=False))
        return 2
    out = [run_case(c) for c in sel]
    fails = [r for r in out if r["verdict"] == "FAIL"]
    known = [r for r in out if r["verdict"] == "KNOWN"]
    stale = [r for r in out if r["verdict"] == "STALE"]
    # §9.68a 第二处：cases 与 len(results) 原来是同一个数写在两处 ⇒ 改成派生 + 断言，
    # 两个会各自演化的字段总有一天会不一致（同 §9.54 声明集合 vs 发射集合）。
    assert len(out) == len(sel), "results 条数与选中用例数不一致"
    for r in out:  # 人类可读走 stderr
        print("[edge] %-22s %-22s %-10s rc=%d ⇒ %s"
              % (r["edge"], r["state"], r["kind"], r["actual"]["rc"], r["verdict"]), file=sys.stderr)
    # ★ 结局字段必须与自证结论同源（arch 陈方弦 2026-11-28 16:12 §9.81b）：
    #   原状 ok 只看 fails/stale，而 self_check.neg_control_alive=false 时 ok 仍为 true
    #   ⇒ 同一份 JSON 里两个字段互相矛盾（相隔不到 120 字符），失败信号只在 stderr。
    #   判据：一处判红，处处红；两个字段互相蕴含（alive=false ⇒ ok=false）必须由输出自己检出。
    dead = bool(self_check is not None and not self_check["neg_control_alive"])
    ok = (not fails) and (not stale) and (not dead)
    code = ("E_SELF_CHECK_DEAD" if dead else
            "E_KNOWN_STALE" if stale else
            "E_CASE_FAIL" if fails else "")
    assert not (dead and ok), "E_VERDICT_CONTRADICTION: alive=false 却 ok=true"
    if dead:
        print("[edge] E_SELF_CHECK_DEAD: 负控子进程没红（rc=%d）⇒ 这条红路已经失效，判据变成装饰"
              % self_check["neg_control_rc"], file=sys.stderr)
    if stale:
        print("[edge] E_KNOWN_STALE: %d 条 KNOWN 已不再复现为 KNOWN ⇒ 例外过期，必须更新判据"
              % len(stale), file=sys.stderr)
    # 末行必须是可 json.loads 的 JSON（含点名五字段 + code）
    _payload = {
        "ok": ok,
        "code": code,               # ★ 消费者不必靠退出码推原因（rc 一码多义，今晚已踩三次）
        "cases": len(out),          # 派生自 len(out)，不独立计数
        "fail": len(fails),
        "stale": len(stale),
        "self_check": self_check,
        "known_due": [{"edge": r["edge"], "state": r["state"],
                       "trigger": r.get("trigger", ""),
                       "consumer": r.get("consumer", ""),
                       # consumer 为空 ⇒ 这条例外只有"契约"没有"机制"（arch §五：语气无法校验，值可以）
                       "status": "mechanism" if r.get("consumer") else "contract_only",
                       "expires_when": r.get("expires_when", "")}
                      for r in known],
        "known_issues": [{"edge": r["edge"], "state": r["state"], "why": r["why"],
                          "expires_when": r.get("expires_when", ""),
                          "owner": r.get("owner", ""),
                          "reproduce": r.get("reproduce", "")} for r in known],
        "stale_known": [{"edge": r["edge"], "state": r["state"]} for r in stale],
        "results": out,
    }
    # ★ 形态自检（每次运行都跑，不是我改完之后的承诺）：
    #   ① 输出恰 1 行且可 json.loads  ② 含 ok/code/cases 三键  ③ results 条数 = cases
    _line = json.dumps(_payload, ensure_ascii=False)
    assert "\n" not in _line, "E_SHAPE: 末行 JSON 被换行打断"
    _back = json.loads(_line)
    assert all(k in _back for k in ("ok", "code", "cases")), "E_SHAPE: 缺 ok/code/cases"
    assert len(_back["results"]) == _back["cases"] == len(out), "E_SHAPE: cases 与 results 不一致"
    assert (_back["code"] == "") == bool(_back["ok"]), "E_SHAPE: code 与 ok 不同源"
    print(_line)
    # §9.86d：一码多义会让"证明成立"和"场子没搭对"给出同一个答案（arch 本轮就撞了 E_ENV）。
    #   0 全绿 ｜ 1 用例红 ｜ 2 E_ENV/用法 ｜ 3 E_KNOWN_STALE ｜ 4 E_SELF_CHECK_DEAD
    if dead:
        return 4
    if stale:
        return 3
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
