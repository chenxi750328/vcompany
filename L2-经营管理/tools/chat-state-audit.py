#!/usr/bin/env python3
"""chat-state-audit.py —— `state` 是流水标签，不是状态：把"同一封同时取互斥值"的地方数出来。

★ 由来（VP main 2026-12-01T04:0x 复算）：
  同一 `sent_at` 下 state 组 = ['deferred', 'acked_running'|'not_acked', 'replied']
  ⇒ **`deferred` 与 `replied` 在同一次发送里并存**。
  判据：**一个字段若在一次记录里可同时取两个互斥值，"取到某个值"就不构成任何证据。**
  ⇒ 任何 `state == "sent"` 的下游判据都必须先证明"同封没有 stubbed/deferred 行"。

用法：python3 tools/chat-state-audit.py [--limit 5]
rc: 0 无冲突 / 3 有冲突（findings） / 2 台账不存在
"""
import argparse
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE = os.environ.get("AG_CHAT_STORE") or os.path.join(ROOT, "data", "dispatch", "chats.jsonl")
TERMINAL = ("deferred", "stubbed", "not_acked", "acked_running", "replied", "sent")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=5)
    a = ap.parse_args()
    if not os.path.exists(STORE):
        print("台账不存在：%s" % STORE)
        return 2
    by_chat = collections.defaultdict(list)
    bad = 0
    for ln, raw in enumerate(open(STORE, encoding="utf-8"), 1):
        raw = raw.strip()
        if not raw:
            continue
        try:
            r = json.loads(raw)
        except ValueError:
            bad += 1
            continue
        cid = r.get("chat_id")
        if cid:
            by_chat[cid].append((ln, r))
    # ★ 两个口径必须分开（我第一版只按 chat_id 归组 ⇒ 把"deferred 之后被摘要投出、然后对方回了"
    #   这条**正常演进**也算成冲突，报了 229 条。判据：**并发冲突要按"同一次发送"判，不是按 chat 判**。）
    progress, conflicts = [], []
    by_send = collections.defaultdict(set)
    for cid, items in by_chat.items():
        states = {str(r.get("state")) for _, r in items if r.get("state")}
        for _, r in items:
            if r.get("state"):
                by_send[(cid, str(r.get("sent_at")))].add(str(r.get("state")))
        if "deferred" in states and (states & {"stubbed", "not_acked", "acked_running", "replied", "sent"}):
            progress.append((cid, sorted(states), len(items)))
    for key, states in by_send.items():
        if "deferred" in states and (states & {"stubbed", "not_acked", "acked_running", "replied", "sent"}):
            conflicts.append((key[0], key[1], sorted(states)))
    print("chat_id 数=%d｜行数=%d｜坏行=%d" % (len(by_chat), sum(len(v) for v in by_chat.values()), bad))
    print("① 同一 chat 经历过 deferred 后又出现过已投态（**正常演进**，不是冲突）= %d" % len(progress))
    print("② ★ 同一 chat + **同一 sent_at** 内同时取互斥 state（state 跨阶段记账，不是单一状态）= %d" % len(conflicts))
    for cid, sat, states in conflicts[:a.limit]:
        print("  %s  sent_at=%s  states=%s" % (cid, sat, states))
    print("⇒ 读法（判据）：②>0 ⇒ `state` 记的是「这一路发生过哪些阶段」，不是「现在处于什么状态」。")
    print("   · `state==replied` **推不出**「直投成功」（可能先 deferred 再被摘要投出）")
    print("   · `state==deferred` **推不出**「没送到」（可能随后合并投递并已被回复）")
    print("   ⇒ 要判投递结果只能看 `delivered_real` / `send_rc`；要判「为什么没直投」只能看 `send_args` + `deferred_reason`。")
    return 3 if conflicts else 0


if __name__ == "__main__":
    sys.exit(main())
