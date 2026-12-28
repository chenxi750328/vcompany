#!/usr/bin/env python3
"""判据件：签名时效（陈方瑟 2026-11-29T01:45 §四）。

一阶 正例：signed_live_hash == live ⇒ 无 stale 无 unjudgeable（rc=0）
二阶 反例 A：老签无 signed_live_hash ⇒ **unjudgeable**（rc=21，不是 0）
二阶 反例 B：signed_live_hash != live ⇒ **stale**（rc=20）：内容在签署后被改过
二阶 反例 C：replaces.intent_hash != live ⇒ **stale**：刚重签（两者相等的恒真时刻）也算 stale
三阶 变异：把 signed_live_hash 判定换成纯 intent_hash == live ⇒ 反例 B 翻绿（证明它保住的正是这一格）
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "sign-supersede-audit.py")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import importlib.util as _u
_sp = _u.spec_from_file_location("ti", os.path.join(ROOT, "tools", "task-intent.py"))
_ti = _u.module_from_spec(_sp)
_sp.loader.exec_module(_ti)
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def card(cid, ags, ac="AC-1 文本"):
    r = {"id": cid, "title": "t", "status": "open", "owner_seat": "x",
         "acceptance_criteria": ac, "test_cases": [], "agreements": ags,
         "created_ts": "2026-11-01T00:00:00+08:00", "updated_ts": "2026-11-01T00:00:00+08:00"}
    return r


def run(rows, *extra, tool=TOOL):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "reg.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    env = dict(os.environ, TASK_REGISTRY=p)
    r = subprocess.run([sys.executable, tool, "--json"] + list(extra), capture_output=True, text=True, env=env)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"_raw": (r.stdout + r.stderr)[-300:]}


def main():
    base = card("C1", [])
    h0 = _ti.intent_hash(base)["hash"]

    print("一阶 正例：signed_live_hash == live")
    c = card("C1", [{"role": "executor", "by": "a", "intent_hash": h0, "signed_live_hash": h0}])
    rc, j = run([c])
    ck("rc=0 且 false=0 null=0", rc == 0 and j["cards_current_sign_ok_false"] == 0
       and j["cards_current_sign_ok_null"] == 0, j.get("cards_current_sign_ok_true"))

    print("\n二阶 A：老签（只有 intent_hash）⇒ 判不出来，不是通过")
    c = card("C1", [{"role": "executor", "by": "a", "intent_hash": h0}])
    rc, j = run([c])
    ck("rc=21 且 null=1", rc == 21 and j["cards_current_sign_ok_null"] == 1, (rc, j.get("code")))

    print("\n二阶 B：内容在签署后被改 ⇒ stale")
    c = card("C1", [{"role": "executor", "by": "a", "intent_hash": h0, "signed_live_hash": h0}], ac="AC-2 改了")
    rc, j = run([c])
    ck("rc=20 且 false=1", rc == 20 and j["cards_current_sign_ok_false"] == 1, (rc, j.get("code")))

    print("\n二阶 C：**合法重签**（live==signed，replaces 指向旧内容）⇒ 不红，refs_stale_n=1")
    hnew = _ti.intent_hash(card("C1", [], ac="AC-2 改了"))["hash"]
    c = card("C1", [{"role": "executor", "by": "a", "intent_hash": hnew, "signed_live_hash": hnew,
                     "replaces": {"intent_hash": h0, "at": "2026-11-29T01:00:00+08:00", "by": "a"}}],
             ac="AC-2 改了")
    rc, j = run([c])
    ck("rc=0（**重签解除红色**）且 refs_stale_n=1（旧引用只计数）",
       rc == 0 and j.get("refs_stale_n") == 1 and j.get("cards_current_sign_ok_false") == 0,
       (rc, j.get("refs_stale_n"), j.get("cards_current_sign_ok_false")))

    print("\n二阶 D：**改了内容但没重签** ⇒ current_sign_ok=false ⇒ rc=20")
    c = card("C1", [{"role": "executor", "by": "a", "intent_hash": h0, "signed_live_hash": h0}], ac="AC-3 又改")
    rc, j = run([c])
    ck("rc=20 且 cards_current_sign_ok_false=1", rc == 20 and j.get("cards_current_sign_ok_false") == 1,
       (rc, j.get("cards_current_sign_ok_false")))

    print("\n二阶 E：签名级三档**互斥**（合计 == signatures_total）")
    rc, j = run([c])
    tot = j.get("signatures_total")
    parts = j.get("sig_consistent", 0) + j.get("sig_signature_stale", 0) + j.get("sig_unjudgeable", 0)
    ck("三档合计 == 签名总数 且 tiers_mutually_exclusive=true",
       tot == parts and j.get("tiers_mutually_exclusive") is True, (tot, parts))

    print("\n二阶 F（陈方瑟 02:56 §一）：**零桶恒打印** —— ① 为 0 也必须有一行")
    c = card("C1", [{"role": "executor", "by": "a", "intent_hash": h0}])   # 无 signed_live_hash ⇒ ①=0
    d = tempfile.mkdtemp()
    pp = os.path.join(d, "reg.jsonl")
    open(pp, "w", encoding="utf-8").write(json.dumps(c, ensure_ascii=False) + "\n")
    r = subprocess.run([sys.executable, TOOL], capture_output=True, text=True,
                       env=dict(os.environ, TASK_REGISTRY=pp))
    txt = r.stdout
    ck("文本输出里 ① 这一行存在且为 0 条（零计数不印 ⇒ 合计不可加）",
       "① CONSISTENT" in txt and "**0 条**" in txt, txt[:200])
    ck("文本输出里有『合计可加性』一行（读者能用算术发现漏档）", "合计可加性" in txt, txt[-300:])
    ck("⑤ 历史空串 hash 行也打印（零桶）", "⑤ 历史空串 hash 行" in txt, "")

    print("\n二阶 G（她 §二）：一卡两签，一新一旧 ⇒ 卡级只能落一档（必须声明不可加）")
    c = card("C1", [
        {"role": "executor", "by": "a", "intent_hash": h0, "signed_live_hash": h0},          # 新签：一致
        {"role": "dispatcher", "by": "b", "intent_hash": h0},                                 # 老签：判不出来
    ])
    rc, j = run([c])
    cbt = j.get("cards_by_tier") or {}
    ck("签名级 1 一致 + 1 不可判（可加 n_of_m 成立）",
       j.get("sig_consistent") == 1 and j.get("sig_unjudgeable") == 1
       and j.get("tiers_mutually_exclusive") is True,
       (j.get("sig_consistent"), j.get("sig_unjudgeable")))
    ck("卡级只落 1 档（unjudgeable=1、consistent=0）且 note 写明**不可加**",
       cbt.get("unjudgeable") == 1 and cbt.get("consistent") == 0
       and "不可加" in (j.get("cards_by_tier_note") or ""), cbt)

    print("\n二阶 H（她 §二 两方向）：签A → 改内容 → 签B")
    c_pre = card("C1", [{"role": "executor", "by": "a", "intent_hash": h0, "signed_live_hash": h0}],
                 ac="AC-2 改了")
    rc1, j1 = run([c_pre])
    c_post = card("C1", [{"role": "executor", "by": "a", "intent_hash": hnew, "signed_live_hash": hnew,
                          "replaces": {"intent_hash": h0, "at": "2026-11-29T01:00:00+08:00", "by": "a"}}],
                  ac="AC-2 改了")
    rc2, j2 = run([c_post])
    ck("方向一：只有旧签时**签名级落 ②** 且卡级 false=1（两个条件都要，不许用 or 兜）",
       rc1 == 20 and j1.get("sig_signature_stale") == 1 and j1.get("cards_current_sign_ok_false") == 1,
       (rc1, j1.get("sig_signature_stale"), j1.get("cards_current_sign_ok_false")))
    ck("方向二：重签后落 ①（rc=0 / sig_consistent=1 / refs_stale_n=1）",
       rc2 == 0 and j2.get("sig_consistent") == 1 and j2.get("refs_stale_n") == 1,
       (rc2, j2.get("sig_consistent"), j2.get("refs_stale_n")))

    print("\n二阶 J（她 03:02 §四③）：**只问最新那条签** —— 残留旧签不许把卡永久判红")
    c = card("C1", [
        {"role": "executor", "by": "a", "intent_hash": h0, "signed_live_hash": h0,
         "signed_at": "2026-11-29T01:00:00+08:00"},                                  # 旧签：已失效
        {"role": "dispatcher", "by": "b", "intent_hash": hnew, "signed_live_hash": hnew,
         "signed_at": "2026-11-29T02:30:00+08:00"},                                  # 新签：覆盖当前内容
    ], ac="AC-2 改了")
    rc, j = run([c])
    ck("rc=0（最新签判绿）且签名级 stale 仍计 1 条（两档不合并）",
       rc == 0 and j.get("sig_signature_stale") == 1 and j.get("cards_current_sign_ok_true") == 1,
       (rc, j.get("sig_signature_stale"), j.get("cards_current_sign_ok_true")))
    ck("残留旧签但仍判绿的卡数 = 1（★ 原实现这里会永久 rc=20）",
       j.get("cards_current_sign_has_lingering_stale") == 1, j.get("cards_current_sign_has_lingering_stale"))
    # ★ 断言不许写成 `ck(..., True, ...)`（恒真 = 假绿）。这里直接调 audit() 拿 current_sign，
    #   验"判定对象被点名"这件事本身：哪个 role、哪个时刻、以什么为基准挑出来的。
    _spa = _u.spec_from_file_location("ssa", TOOL)
    _ssa = _u.module_from_spec(_spa)
    _spa.loader.exec_module(_ssa)
    _o = _ssa.audit(_ssa.load_cards(pp)[0][1] if False else c, hnew, None)
    ck("判定对象点名：current_sign.role=dispatcher 且 basis=latest_by_ts",
       (_o.get("current_sign") or {}).get("role") == "dispatcher"
       and (_o.get("current_sign") or {}).get("basis") == "latest_by_ts",
       _o.get("current_sign"))

    print("\n二阶 K：最新那条签是旧的（覆盖的内容已变）⇒ 即使更早有一条一致也判红")
    c = card("C1", [
        {"role": "dispatcher", "by": "b", "intent_hash": hnew, "signed_live_hash": hnew,
         "signed_at": "2026-11-29T01:00:00+08:00"},                                  # 早：一致
        {"role": "executor", "by": "a", "intent_hash": h0, "signed_live_hash": h0,
         "signed_at": "2026-11-29T02:30:00+08:00"},                                  # 晚：已失效
    ], ac="AC-2 改了")
    rc, j = run([c])
    ck("rc=20（问最新签，不被更早的绿签豁免）",
       rc == 20 and j.get("cards_current_sign_ok_false") == 1, (rc, j.get("cards_current_sign_ok_false")))

    print("\n二阶 I（她 §三）：历史空串 hash 必须**单列**，不许与 hash_unavailable 合并")
    hb = _ti.intent_hash(card("C1", [], ac="AC-2 改了"))["hash"]
    c = card("C1", [{"role": "executor", "by": "a", "intent_hash": hb, "signed_live_hash": hb}],
             ac="AC-2 改了")
    c["change_history"] = [
        {"at": "2026-11-29T00:10:00+08:00", "action": "intent_changed",
         "old_intent_hash": "", "new_intent_hash": ""},                       # 旧路径：空串
        {"at": "2026-11-29T03:00:00+08:00", "action": "intent_changed",
         "old_intent_hash": None, "new_intent_hash": None,
         "hash_unavailable": "E_AC_SHAPE_UNSUPPORTED"},                       # 新路径：None + 码
    ]
    rc, j = run([c])
    ck("空串行 1（legacy）与 hash_unavailable 行 1（新）**分开计数**",
       j.get("legacy_empty_hash_rows") == 1 and j.get("hash_unavailable_rows") == 1,
       (j.get("legacy_empty_hash_rows"), j.get("hash_unavailable_rows")))
    ck("note 写死『空串 ≠ 无变化』", "空串 ≠ 无变化" in (j.get("legacy_empty_hash_note") or ""), "")

    print("\n二阶c 判读依据：混合时间戳必须被拒（陈方瑟 05:16 §二/§三）")
    # ① 构造输入覆盖"无 ts 回退"分支（她说得对：0 次触发 = 没验证过 ⇒ 必须自己造一条走进去）
    c_nt = card("C9", [{"role": "dispatcher", "by": "a", "intent_hash": h0, "signed_live_hash": h0},
                       {"role": "executor", "by": "b", "intent_hash": h0, "signed_live_hash": h0}])
    rc, j = run([c_nt])
    ck("两条签都无 ts ⇒ 走 latest_by_order，且**被计数**",
       j.get("cards_current_sign_basis_by_order_n") == 1, j.get("cards_current_sign_basis_by_order_n"))
    ck("无 ts 的卡 rc=0（回退本身不算缺陷，只是可靠性低）", rc == 0, rc)
    # ② 混合：一条带时刻、一条不带 ⇒ 「最新」无定义 ⇒ 拒
    c_mx = card("C8", [{"role": "dispatcher", "by": "a", "intent_hash": h0, "signed_live_hash": h0,
                        "at": "2026-11-29T01:00:00+08:00"},
                       {"role": "executor", "by": "b", "intent_hash": h0, "signed_live_hash": h0}])
    rc, j = run([c_mx])
    ck("混合 ⇒ code=E_SIGN_ORDER_AMBIGUOUS（不静默退到出现顺序）",
       j.get("code") == "E_SIGN_ORDER_AMBIGUOUS", j.get("code"))
    ck("混合 ⇒ rc=20（数据缺陷，不是不可判）", rc == 20, rc)
    ck("混合卡必须被点名（sample 里能查到 id）", "C8" in (j.get("cards_current_sign_basis_mixed_sample") or []),
       j.get("cards_current_sign_basis_mixed_sample"))
    ck("混合时计数 cards_current_sign_basis_mixed_n=1", j.get("cards_current_sign_basis_mixed_n") == 1,
       j.get("cards_current_sign_basis_mixed_n"))

    print("\n三阶 变异：把 signed_live_hash 判定换成 intent_hash == live")
    src = open(TOOL, encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-ssa-%d.py" % os.getpid())
    open(mut, "w", encoding="utf-8").write(
        src.replace('        slh = a.get("signed_live_hash")', '        slh = a.get("intent_hash")', 1))
    try:
        # 变异体若把判据换成 intent_hash==live，则必须给它一张 intent_hash==live 的卡才会翻绿
        c = card("C1", [{"role": "executor", "by": "a", "intent_hash": hnew,
                         "signed_live_hash": "deadbeef"}], ac="AC-2 改了")
        rc, j = run([c], tool=mut)
        ck("变异体 rc=0 ⇒ 反例 B 会失败（证明 signed_live_hash 就是保住这一格的那一处）", rc == 0, rc)
    finally:
        os.remove(mut)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
