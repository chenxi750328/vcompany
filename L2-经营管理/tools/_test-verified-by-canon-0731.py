#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：`verified_by_ag` 写入三约束（陈方弦 chat-…123739 §六 三条建议，2026-11-29 12:37）。

一阶（坏形状必须被拒）：中文别名不许原样写进 ag_id 格；解析不出的名字拒写；`wake`（自动化组件）拒写。
二阶（正控）：别名写入后**归一**成 L0 的 ag_id 且原文进留痕；有 --reason 才允许写；
             改主意重签后旧核验**必须撤销并留痕**（不是静默清空），而没改内容的一般操作不许清。
三阶（变异）：去掉归一那两行 ⇒ ①-1 必红（证明这一条抓的是那行代码）。
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile

# ★ 2026-11-29T20:33（陈正飞）：原来这里硬编码 BASE="/home/cx/dptest" ——
#   后果不是"不精确"，是**判据在别处跑量的是主树**（TSK-DEL-0563 同族）：
#   我把 tools/task-update.py 复制到临时目录改一个词再跑本判据，四次全绿 —— 因为它读的仍是主树那份。
#   那一刻的绿既不是"没回归"也不是"判据不敏感"，是**判据根本没量被测物**。
#   ⇒ 改法：允许 DPTEST_ROOT 覆盖，默认不变（不改变任何现有行为，只是让"换个地方量"成为可能）。
BASE = os.environ.get("DPTEST_ROOT") or "/home/cx/dptest"
# ★ 2026-12-05 12:3x（CTO）：本判据写的是「陈方弦」这个名字，而写入方 sid 原来是 chenzhengfei 的会话。
#   新的签名归属闸（E_VERIFIER_NOT_SIGNER）下那属于跨席代签 ⇒ rc=27，本判据测的"别名归一"就走不到了。
#   夹具改用**被写的那个席位自己的会话**：测的仍是别名归一，不是放宽门。
ZQ_SID = "session-10bc88c7-7481-4011-b55a-c552253742f8"
SID = "session-90069e51-2e0c-4c25-a0a1-2f867443a0da"
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s" % name)
        if detail != "":
            print("     → %s" % (str(detail)[:300],))


def mkfix(tid="TSK-DEL-FIX1", vb=None):
    d = tempfile.mkdtemp(prefix="vb-")
    reg = os.path.join(d, "task-registry.jsonl")
    row = {"id": tid, "status": "in_progress", "owner_seat": "chenzhengfei", "title": "夹具",
           "process_template": "WO-FIX",
           "acceptance_criteria": ["AC1 跑 python3 tools/x.py ⇒ rc=0"], "note": "夹具",
           "agreements": []}
    if vb is not None:
        row["verified_by_ag"] = vb
    open(reg, "w", encoding="utf-8").write(json.dumps(row, ensure_ascii=False) + "\n")
    return d, reg


def rows(reg):
    return [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()]


def upd(reg, *args, sid=None):
    # ★ 2026-12-05 12:3x（CTO）：核验人必须由核验席自己的会话写入（E_VERIFIER_NOT_SIGNER）。
    #   本判据里写 chenzhengqi 名字的格子，必须用 chenzhengqi 的会话；否则测不到原本要测的东西。
    env = dict(os.environ, TASK_REGISTRY=reg, DSH_SESSION_ID=(sid or SID))
    return subprocess.run([sys.executable, os.path.join(BASE, "tools", "task-update.py"),
                           "--id", rows(reg)[-1]["id"]] + list(args),
                          capture_output=True, text=True, env=env, timeout=300)


def amend(reg, ac, why):
    env = dict(os.environ, TASK_REGISTRY=reg, DSH_SESSION_ID=SID)
    return subprocess.run([sys.executable, os.path.join(BASE, "tools", "task-amend.py"),
                           "--id", rows(reg)[-1]["id"], "--set-ac", ac, "--ac-reason", why,
                           "--sign", "dispatcher", "--by-session", SID],
                          capture_output=True, text=True, env=env, timeout=300)


def main():
    print("[① 一阶：这一格只许写 L0 认得的人，且写下就是 ag_id 形]")
    d, reg = mkfix()
    r = upd(reg, "--verified-by", "陈方弦", "--reason", "夹具：独立第二席已核")
    last = rows(reg)[-1]
    ck("①-1 中文别名写入后**落库值是 ag_id**（陈方弦 → chenfangxian），不是原样写进去",
       r.returncode == 0 and last.get("verified_by_ag") == "chenfangxian",
       (r.returncode, last.get("verified_by_ag")))
    _hist = [h for h in (last.get("change_history") or []) if h.get("action") == "verified_by"]
    ck("①-2 原始写法没丢（value_raw 进留痕）：不改写输入，也不假装输入就是 ag_id",
       bool(_hist) and _hist[-1].get("value_raw") == "陈方弦", _hist[-1] if _hist else None)

    d2, reg2 = mkfix("TSK-DEL-FIX2")
    n0 = len(rows(reg2))
    r2 = upd(reg2, "--verified-by", "张三不存在", "--reason", "x")
    ck("①-3 解析不出的名字 ⇒ rc=22 拒写，且**台账零新增**（拒写不是'写完再说'）",
       r2.returncode == 22 and len(rows(reg2)) == n0 and "E_VERIFIER_UNKNOWN_ACTOR" in (r2.stdout + r2.stderr),
       (r2.returncode, len(rows(reg2)) - n0))

    d3, reg3 = mkfix("TSK-DEL-FIX3")
    r3 = upd(reg3, "--verified-by", "wake", "--reason", "x")
    ck("①-4 自动化组件（wake）不是席位 ⇒ rc=22 拒写（它没有资格核验）",
       r3.returncode == 22 and "E_VERIFIER_NOT_ACTOR" in (r3.stdout + r3.stderr), r3.returncode)

    print("\n[② 二阶：这一格是 RR-05 唯一依据 ⇒ 写它必须有 --reason]")
    d4, reg4 = mkfix("TSK-DEL-FIX4")
    n4 = len(rows(reg4))
    r4 = upd(reg4, "--verified-by", "chenzhengqi", sid=ZQ_SID)
    ck("②-1 无 --reason ⇒ rc=20 且点名 E_VERIFIED_BY_NEEDS_REASON，台账零新增",
       r4.returncode == 20 and "E_VERIFIED_BY_NEEDS_REASON" in (r4.stdout + r4.stderr)
       and len(rows(reg4)) == n4, (r4.returncode, len(rows(reg4)) - n4))
    r5 = upd(reg4, "--verified-by", "chenzhengqi", "--reason", "夹具：命令/rc/证据都给了", sid=ZQ_SID)
    _h5 = [h for h in (rows(reg4)[-1].get("change_history") or []) if h.get("action") == "verified_by"]
    ck("②-2 有 reason ⇒ 写入且留痕带 note_sha8（核验依据可复算）",
       r5.returncode == 0 and bool(_h5) and bool(_h5[-1].get("note_sha8")),
       (_h5[-1] if _h5 else None))

    print("\n[③ 二阶：改主意（intent 变）⇒ 旧核验必须失效且留痕]")
    d6, reg6 = mkfix("TSK-DEL-FIX6", vb="chenzhengqi")
    amend(reg6, "AC1 跑 python3 tools/a.py ⇒ rc=0", "第一次改")
    r7 = amend(reg6, "AC1 跑 python3 tools/b.py ⇒ rc=0", "第二次：改主意")
    last6 = rows(reg6)[-1]
    acts = [h.get("action") for h in (last6.get("change_history") or [])]
    ck("③-1 重签后 verified_by_ag **被清空**，且落 verified_by_ag_revoked（不是静默清空）",
       r7.returncode == 0 and not str(last6.get("verified_by_ag") or "").strip()
       and "verified_by_ag_revoked" in acts, (last6.get("verified_by_ag"), acts[-4:]))
    _h6 = [h for h in (last6.get("change_history") or []) if h.get("action") == "verified_by_ag_revoked"]
    ck("③-2 撤销留痕带 from（旧值）与 intent_changed_reason（为什么失效）",
       bool(_h6) and _h6[-1].get("from") == "chenzhengqi" and bool(_h6[-1].get("intent_changed_reason")),
       _h6[-1] if _h6 else None)

    d8, reg8 = mkfix("TSK-DEL-FIX8", vb="chenzhengqi")
    upd(reg8, "--note-append", "--note", "夹具：只加一段备注，不动 AC")
    last8 = rows(reg8)[-1]
    ck("③-3 正控：没改 intent 的一般操作**不许**清核验（否则撤销变成常态，等于没有核验）",
       str(last8.get("verified_by_ag") or "") == "chenzhengqi", last8.get("verified_by_ag"))

    print("\n[⑤ 截断归属：120 字上限属于 --note-append，核验依据不截（陈正齐 12:41 纠正）]")
    _long = "第二席核验通过（夹具）：" + "①②③④⑤⑥⑦⑧⑨" * 18 + "非自核。"
    d10, reg10 = mkfix("TSK-DEL-FIXA")
    r10 = upd(reg10, "--verified-by", "chenzhengqi", "--reason", _long, sid=ZQ_SID)
    _h10 = [h for h in (rows(reg10)[-1].get("change_history") or []) if h.get("action") == "verified_by"]
    _h10 = _h10[-1] if _h10 else {}
    ck("⑤-1 核验依据原样留下：reason_len == 实际字数（>120 也不截），reason_sha8 命中全文",
       r10.returncode == 0 and _h10.get("reason_len") == len(_long)
       and _h10.get("reason_sha8") == hashlib.sha256(_long.encode("utf-8")).hexdigest()[:8],
       (_h10.get("reason_len"), len(_long)))
    d11, reg11 = mkfix("TSK-DEL-FIXB")
    _note300 = "完工说明" + "很长的执行者叙事" * 30
    upd(reg11, "--note-append", "--note", _note300)
    _h11 = [h for h in (rows(reg11)[-1].get("change_history") or []) if h.get("action") == "note"]
    _h11 = _h11[-1] if _h11 else {}
    ck("⑤-2 --note-append 那条才是被截的：action=note.reason 长度 == 120（上限）",
       len(str(_h11.get("reason") or "")) == 120, len(str(_h11.get("reason") or "")))
    _src5 = open(os.path.join(BASE, "tools", "task-update.py"), encoding="utf-8").read()
    # ★ 2026-11-29T16:21 陈正齐的敏感性测试（他要求把这条特性写进断言名，否则下一个人会读错）：
    #    原文未改 ⇒ 绿｜「属于」→「属」⇒ **红**（语义完全没变也红）｜「无截断」→「不截断」⇒ **红**｜短语外改标点 ⇒ 绿
    #   ⇒ 本断言是**字面量匹配**，方向是"宁可误红"：
    #     · 好的一面：谁把措辞改回旧的立刻打红 ⇒ 防回退有效；
    #     · 要留神的一面：**它不是语义判据**。将来有人把说明改得**更准**
    #       （例如补一句「仅 append_verify 路径」），这条照样红 —— 那时别当成回归。
    #   ⇒ 判据：断言名里必须点明"字面量"，不点明就等于让它冒充"说明写对了"的证明。
    ck("⑤-3【字面量匹配 · 非语义判据】台账说明含两处归属短语（120 上限属 --note-append；"
       "verified_by.reason 无截断）—— 改措辞即红，改得更准也会红",
       "120 字上限属于 --note-append" in _src5 and "verified_by.reason 无截断" in _src5, "")

    print("\n[④ 三阶：变异 ⇒ ①-1 必红]")
    _src = open(os.path.join(BASE, "tools", "task-update.py"), encoding="utf-8").read()
    _anchor = '''        if _canon2 and _canon2 != _raw_vb:
            new_row["verified_by_ag"] = _canon2'''
    ck("④-0 变异锚点存在（归一那两行）", _anchor in _src, "锚点未命中")
    if _anchor in _src:
        _mut = _src.replace(_anchor, '''        if False:
            new_row["verified_by_ag"] = _canon2''', 1)
        _mp = os.path.join(BASE, "tools", "_mut_vb_canon.py")
        try:
            open(_mp, "w", encoding="utf-8").write(_mut)
            d9, reg9 = mkfix("TSK-DEL-FIX9")
            env = dict(os.environ, TASK_REGISTRY=reg9, DSH_SESSION_ID=SID)
            r9 = subprocess.run([sys.executable, _mp, "--id", rows(reg9)[-1]["id"],
                                 "--verified-by", "陈方弦", "--reason", "夹具"],
                                capture_output=True, text=True, env=env, timeout=300)
            ck("④-1 去掉归一 ⇒ 落库变回『陈方弦』（证明 ①-1 的绿由那两行产生，不是巧合）",
               rows(reg9)[-1].get("verified_by_ag") == "陈方弦",
               (r9.returncode, rows(reg9)[-1].get("verified_by_ag")))
        finally:
            if os.path.exists(_mp):
                os.unlink(_mp)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/task-update.py@verified_by_ag + tools/task-amend.py@revoke",
                      "measured_domain": OK + FAIL, "target_domain": OK + FAIL,
                      "pass": OK, "fail": FAIL, "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
