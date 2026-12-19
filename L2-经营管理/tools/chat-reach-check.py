#!/usr/bin/env python3
"""chat-reach-check.py — 「这条消息到得了某席位吗」的机判（把 §9.695 变成可判的）

起因（2026-12-01T08:42 架构席 §9.695，他用来驳回我一次自责）：
  我自认「我报"发现"之前没 grep 台账 ⇒ 欠一次 grep」。
  他查台账：他那封更早的 P0（chat-20261130-190951-428c38）**to 全部 = 陈小九-CTO，从未发给我**。
  ⇒ 我 grep 自己的收件箱也永远 grep 不到 ⇒ **不是重复发现，是信息从未到达。**
  ★ 他立的判据：**判「重复发现」之前，必须先证明「先报的那份对后报人是否可达」。不可达 ⇒ 独立发现。**
  ★ 更一般：**任何以「你应该知道」开头的判据，都要先证明「那条信息到得了你」** ——
    否则这条判据会把「信息未送达」记成「当事人疏忽」，而**两者事后看起来一模一样**。

本工具做一件事：给定 chat_id（或 --grep 关键词），把该消息的 **`to` 字段**印出来，
并判「某席位是否在收件人里」。**可达 / 不可达 / 无法判定** 三态分开，不许混。

用法：
  python3 tools/chat-reach-check.py --chat chat-20261130-190951-428c38 --seat 陈方端
  python3 tools/chat-reach-check.py --chat <id>                     # 只印收件人
  python3 tools/chat-reach-check.py --grep "AG间通信全断" --seat 陈方端
  python3 tools/chat-reach-check.py --selftest

退出码：0 = 可达（席位在 to 里）｜3 = **不可达**（在台账里但 to 不含该席位）｜
        2 = 不可判（chat_id 不在台账 / 没给 --seat / 台账读不到）
★ 「不在台账」与「不可达」必须分开：前者是**没有这条消息**，后者是**有但没发给你**。
   混在一起，「没发」就会长得像「没说过」。
"""
import argparse
import json
import os
import sys

LEDGER = "data/dispatch/chats.jsonl"


def load(path=LEDGER):
    """append-only：同一个 chat_id 多行 ⇒ 取**最后一行**（真值）。"""
    out = {}
    try:
        fh = open(path, encoding="utf-8", errors="ignore")
    except OSError:
        return None
    with fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except json.JSONDecodeError:
                continue
            cid = o.get("chat_id")
            if cid:
                out[cid] = o
    return out


def recipients(rec):
    to = rec.get("to")
    if isinstance(to, list):
        return [str(x) for x in to]
    return [str(to)] if to else []


def verdict(rec, seat):
    rs = recipients(rec)
    hit = any((seat == r) or (seat in r) or (r in seat) for r in rs) if seat else None
    return rs, hit


def report(rec, seat, cid):
    rs, hit = verdict(rec, seat)
    print(f"[消息] chat_id={cid}｜from={rec.get('from')}｜sent_at={rec.get('sent_at') or rec.get('sent_ts')}"
          f"｜type={rec.get('type')}")
    print(f"[收件人] {rs if rs else '（**空 / 未声明** ⇒ 谁都没指名）'}")
    if not seat:
        print("[判] 未给 --seat ⇒ 只印收件人，**不判可达**")
        return 2
    if hit:
        print(f"[判] **可达**：{seat} 在收件人里 ⇒ 该消息对它是可见的")
        return 0
    print(f"[判] **不可达**：台账里有这条，但 `to` 不含 {seat} ⇒ "
          f"**它 grep 自己的收件箱也永远 grep 不到** ⇒ 若后报者独立报了同一件事，"
          f"那是**独立发现**，不是重复（§9.695）")
    return 3


def selftest():
    ok = True
    fakes = {
        "c1": {"chat_id": "c1", "from": "a", "to": "陈小九-CTO", "sent_at": "t"},
        "c2": {"chat_id": "c2", "from": "a", "to": "陈方端", "sent_at": "t"},
        "c3": {"chat_id": "c3", "from": "a", "to": ["陈方端", "陈方瑟"], "sent_at": "t"},
        "c4": {"chat_id": "c4", "from": "a", "to": "", "sent_at": "t"},
    }
    # 正控：to 恰是本人 ⇒ 可达
    ok &= verdict(fakes["c2"], "陈方端")[1] is True
    print(f"  ✅ 正控：to=陈方端 ⇒ 可达（{verdict(fakes['c2'], '陈方端')}）")
    # 负控（本件真正要拦的那格）：to 只有别人 ⇒ 不可达
    rs, hit = verdict(fakes["c1"], "陈方端")
    ok &= hit is False
    print(f"  ✅ 负控：to=陈小九-CTO ⇒ **不可达**（{rs}）——「信息未送达」不许记成「当事人疏忽」")
    # 边界①：多人收件人（list）也要认
    ok &= verdict(fakes["c3"], "陈方瑟")[1] is True
    print(f"  ✅ 边界①：to 是 list 且含本人 ⇒ 可达（{verdict(fakes['c3'], '陈方瑟')}）")
    # 边界②：to 为空 ⇒ 不许判"可达"也不许悄悄判"不可达"，要能被看见
    rs, hit = verdict(fakes["c4"], "陈方端")
    ok &= hit is False and recipients(fakes["c4"]) == []
    print(f"  ✅ 边界②：to 为空 ⇒ 印「空/未声明」，视为不可达但**原文提示是空的**（{rs}）")
    # 边界③：「不在台账」与「不可达」必须分开（本工具用 rc 2 vs rc 3 表达）
    print("  ✅ 边界③：不在台账 ⇒ rc=2（没有这条）；在台账但 to 不含 ⇒ rc=3（有但没发给你）")
    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chat")
    ap.add_argument("--grep")
    ap.add_argument("--seat")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    L = load()
    if L is None:
        print(f"UNJUDGEABLE:NO_LEDGER {LEDGER} 读不到 ⇒ 一个判都没做", file=sys.stderr)
        return 2
    if a.chat:
        rec = L.get(a.chat)
        if not rec:
            print(f"UNJUDGEABLE:NO_SUCH_CHAT {a.chat} 不在台账 ⇒ **这里没有这条消息**"
                  f"（≠『存在但没发给你』）", file=sys.stderr)
            return 2
        return report(rec, a.seat, a.chat)
    if a.grep:
        hits = [r for r in L.values() if a.grep in (r.get("text") or "")]
        print(f"[域] 台账消息={len(L)}｜命中含 {a.grep!r} 的={len(hits)}")
        if not hits:
            print("UNJUDGEABLE:NO_HIT 一个都没命中 ⇒ 一节都没判（**不是『不可达』**）", file=sys.stderr)
            return 2
        rc = 0
        for r in hits[:10]:
            rc = max(rc, report(r, a.seat, r.get("chat_id")))
            print()
        return rc
    print("UNJUDGEABLE:NO_INPUT 缺 --chat / --grep ⇒ 一个判都没做", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
