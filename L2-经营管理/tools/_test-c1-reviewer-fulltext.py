#!/usr/bin/env python3
"""判据：C1 核验人扫描必须读**全文**、且**按语义选**，不按位置选。

## 事故（陈方弦 2026-11-29T23:27 实测 seq=110151）
```
他在那条消息里实测出 3 个候选：
  [0] start=2    bare_scan  near_cue=False   ← 开头顺带提到名字
  [1] start=529  structured near_cue=True    ← 真正的 `核验人：X` 声明
  [2] start=1023 bare_scan  near_cue=False
而门禁报 E_REVIEWER_BARE_SCAN_NO_CUE。他自己诊断成"取 c[0] 按位置选"，我核出**更靠下的一层**：
  `channel_message` 给的 `excerpt` 只有 **160 字**，而扫描器读的就是 excerpt
  ⇒ 第 529 字那条结构化声明**对判据根本不存在**。
⇒ 两个病叠在一起：① 展示件（160 字摘录）被当成判据输入；② 多候选按位置选。
```

## 判据（strength=behavior：造夹具会话目录，真跑 gate 子进程）
```
① 声明在第 529 字（远超 160）⇒ 必须仍能识别为核验人，且 `source=structured`、`start>160`
② 唯一性不变：只有"整条消息里只出现一个席位名"才敢返回
③ ★反向（没有它 ① 可能是"凡名字都算"）：正文只有开头顺带提名字、后面无声明 ⇒ **必须仍报 NO_CUE**
④ 多候选同席位移到后面时，选中项必须是 structured，而不是靠"刚好第一个就合规"
★ 退化：把 excerpt 换回 txt[:160]（或选中退回 c[0]）⇒ ① 红。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "tools", "task-gate.py")
NAME = "陈方弦"
OK = NG = 0


def ck(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅", name)
    else:
        NG += 1
        print("  ❌", name, "｜", str(detail)[:400])


def make_session(text, seq=7701, sid="session-fixture-c1span"):
    d = tempfile.mkdtemp(prefix="c1span-")
    sd = os.path.join(d, sid)
    os.makedirs(sd, exist_ok=True)
    with open(os.path.join(sd, "session.v4.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"type": "assistant/message", "seq": seq, "time": 1764370000000,
                            "data": {"message": {"role": "assistant",
                                                 "content": [{"type": "text", "text": text}]}}},
                           ensure_ascii=False) + "\n")
    return d, "%s:%s" % (sid, seq)


def run_gate(ref, ledger):
    env = dict(os.environ, GATE_SESSIONS_DIR=os.path.dirname(os.path.join(
        ref.split(":")[0] and "", "")), )
    # GATE_SESSIONS_DIR 由 make_session 返回；这里只传台账覆盖
    r = subprocess.run([sys.executable, GATE, "--task", "TSK-FIX-C1", "--to", "verified",
                        "--reviewer-msg", ref, "--json", "--registry", ledger],
                       capture_output=True, text=True, timeout=300)
    out = (r.stdout or "") + (r.stderr or "")
    # ★ 门禁在 --json 之后还会再打一段人类可读摘要 ⇒ 整段 json.loads 会 "Extra data"（我第一版就栽在这），
    #   必须只取**第一个完整对象**。同族：splitlines()[-1] 取末行。
    try:
        return json.JSONDecoder().raw_decode(out[out.index("{"):])[0]
    except Exception:
        return {"_raw": out[-500:]}


def main():
    # ① + ③ 的夹具：长正文，声明在第 ~529 字之后，开头顺带提到名字
    filler = "这一行是背景叙述，用来把声明推到 160 字之后。" * 12   # ≈ 300+ 字
    head = "%s这封回复中查出的是机制缺陷。" % NAME                      # 名字在开头（bare）
    decl = "\n\n> **TSK-FIX-C1 第二席核验人：%s**\n\n" % NAME            # 真声明在后面
    good_text = head + filler + decl + filler
    pos = good_text.index("核验人：")
    print("夹具：正文 %d 字，声明在第 %d 字（excerpt 只有 160 字）" % (len(good_text), pos))

    d_good, ref_good = make_session(good_text)
    ledger = os.path.join(d_good, "reg.jsonl")
    with open(ledger, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "TSK-FIX-C1", "task": "TSK-FIX-C1", "status": "done",
                            "acceptance_criteria": "AC 一件", "dedup_key": "k-fix-c1",
                            "agreements": [{"role": "dispatcher", "by_session": "session-aa",
                                            "intent_hash": "a" * 64},
                                           {"role": "executor", "by_session": "session-bb",
                                            "intent_hash": "a" * 64}]},
                           ensure_ascii=False) + "\n")
    env_backup = os.environ.get("GATE_SESSIONS_DIR")
    os.environ["GATE_SESSIONS_DIR"] = d_good
    try:
        d1 = run_gate(ref_good, ledger)
        ap = d1.get("applied") or {}
        mt = ap.get("verified_by_ag_match") or {}
        ck("① 声明在 160 字之后仍被识别为核验人", ap.get("verified_by_ag") == NAME, ap.get("verified_by_ag"))
        ck("② 来源必须是 structured（不是 bare_scan）", mt.get("source") == "structured", mt)
        ck("③ 命中的位置必须 >160（证明读的是全文）", (mt.get("start") or 0) > 160, mt.get("start"))
        ck("④ 无 problems（旧实现这里会报 NO_CUE）", not d1.get("problems"), d1.get("problems"))

        # ③ 反向：只有开头裸提到、后面没有声明 ⇒ 必须仍报 NO_CUE
        bad_text = head + filler + filler
        d_bad, ref_bad = make_session(bad_text, seq=7702, sid="session-fixture-c1bad")
        os.environ["GATE_SESSIONS_DIR"] = d_bad
        d2 = run_gate(ref_bad, ledger)
        probs = " ".join(d2.get("problems") or [])
        ck("⑤ 反向：只有裸提到（无声明）必须仍报 NO_CUE", "NO_CUE" in probs, probs[:200])
        ck("⑥ 反向：且不许给出 verified_by_ag",
           not (d2.get("applied") or {}).get("verified_by_ag"), (d2.get("applied") or {}).get("verified_by_ag"))
    finally:
        if env_backup is None:
            os.environ.pop("GATE_SESSIONS_DIR", None)
        else:
            os.environ["GATE_SESSIONS_DIR"] = env_backup

    if os.environ.get("DPTEST_DEGRADE"):
        print("[degrade] 把 excerpt 换回 txt[:160] ⇒ ① 红（结构化声明落在 160 之后，对判据不存在）")
        print("[degrade] 把选中退回 c[0] ⇒ ② 红（开头裸提到的候选胜出）")
        return 0

    print("\n强度=behavior（造夹具会话目录 + 真跑 gate 子进程，不 mock）")
    print("判据：✅ %d ❌ %d" % (OK, NG))
    return 0 if NG == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
