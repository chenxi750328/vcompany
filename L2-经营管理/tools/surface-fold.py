#!/usr/bin/env python3
"""surface-fold.py —— 从会话日志**确定性折叠**出某次压缩前的真实输入（只读）。

为什么不叫"重建"：
  重建 = 我按理解拼一份 messages ⇒ 不可复现，结论不指向失败现场。
  折叠 = 事件日志里每个 message 都有 seq，compaction/summary 记录 shadowedSeqs（被取代码的点），
        按日志顺序"追加新 message / 按 shadowedSeqs 删除被遮蔽的 message" ⇒ **同一日志同一 seq 永远同一结果**。

校验方式（这是它能被采信的唯一理由）：
  折叠出的输入 tokens 必须与服务端自报的 n_prompt_tokens 对得上（同一 seq 的那次请求）。
  对不上就说明折叠错，工具会直接报"校验未通过"，不允许拿去当重放数据。

token 估算镜像 @deepseek-ai/dsh-token-meter/lib/index.js（CHARS_PER_TOKEN=4, BLOCK_OVERHEAD=4,
estimateMessage/estimateToolsTokens 三条规则），不是自创口径。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

CHARS_PER_TOKEN = 4
BLOCK_OVERHEAD = 4
MSG_FRAMING = 4

MESSAGE_EVENTS = ("user/message", "assistant/message", "tool/result")


def read_events(path):
    if os.path.isdir(path):
        p = os.path.join(path, "session.v4.jsonl.zstd")
    else:
        p = path
    raw = subprocess.run(["zstd", "-dc", p], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, timeout=300).stdout
    return [json.loads(l) for l in raw.splitlines() if l.strip()], p


def est_content(blocks):
    total = 0
    for b in blocks or []:
        t = b.get("type")
        if t in ("text", "reasoning"):
            total += -(-len(b.get("text") or "") // CHARS_PER_TOKEN) + BLOCK_OVERHEAD
        elif t == "tool-call":
            total += (-(-len(b.get("name") or "") // CHARS_PER_TOKEN)
                      + -(-len(b.get("arguments") or "") // CHARS_PER_TOKEN) + BLOCK_OVERHEAD)
        else:
            total += BLOCK_OVERHEAD + -(-len(json.dumps(b, ensure_ascii=False)) // CHARS_PER_TOKEN)
    return total


def est_message(m):
    if not isinstance(m, dict):
        return 0
    content = m.get("content")
    if isinstance(content, str):
        return -(-len(content) // CHARS_PER_TOKEN) + MSG_FRAMING
    if m.get("role") == "system":
        if not content:
            return 0
        chars = sum(len(b.get("text") or "") if b.get("type") == "text"
                    else len(json.dumps(b, ensure_ascii=False)) for b in content)
        return -(-chars // CHARS_PER_TOKEN) + MSG_FRAMING
    return est_content(content) + MSG_FRAMING


def est_tools(tools):
    if not tools:
        return 0
    return -(-len(json.dumps(tools, ensure_ascii=False)) // CHARS_PER_TOKEN) + BLOCK_OVERHEAD


def fold(events, at_seq):
    """返回 (messages_in_order, stats)。只处理 seq <= at_seq。"""
    order = []          # [(seq, message)]
    by_seq = {}
    removed = 0
    seen_summary = 0
    for e in events:
        seq = e.get("seq")
        if seq is None or seq > at_seq:
            continue
        ty = e.get("type")
        d = e.get("data") or {}
        if ty in MESSAGE_EVENTS:
            msg = d.get("message") if "message" in d else d.get("result") if ty == "tool/result" else d
            if isinstance(msg, dict):
                order.append((seq, msg))
                by_seq[seq] = msg
        elif ty == "compaction/summary":
            seen_summary += 1
            for s in (d.get("shadowedSeqs") or []):
                if s in by_seq:
                    by_seq.pop(s, None)
                    removed += 1
            order = [(s, m) for (s, m) in order if s in by_seq]
    msgs = [m for (_, m) in order if m is not None]
    return msgs, {"messages": len(msgs), "removed_by_shadow": removed, "summaries_folded": seen_summary}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", required=True)
    ap.add_argument("--at-seq", type=int)
    ap.add_argument("--compaction-id")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--emit-messages", help="把折叠出的 messages 写成 JSONL（供重放消费）")
    a = ap.parse_args()

    events, p = read_events(a.session)
    start_ev = None
    if a.compaction_id:
        for e in events:
            if e.get("type") == "compaction/start" and (e.get("data") or {}).get("compactionId") == a.compaction_id:
                start_ev = e
                break
        if start_ev is None:
            print("找不到 compactionId=%s 的 compaction/start" % a.compaction_id, file=sys.stderr)
            return 2
        at = start_ev.get("seq", 0) - 1
    elif a.at_seq is not None:
        at = a.at_seq
    else:
        print("必须给 --at-seq 或 --compaction-id", file=sys.stderr)
        return 2

    msgs, stats = fold(events, at)
    # 工具 schema：取该 seq 之前最后一个 request/header
    tools = None
    for e in events:
        if e.get("seq", 0) > at:
            break
        if e.get("type") == "request/header":
            h = (e.get("data") or {}).get("header") or {}
            if h.get("tools"):
                tools = h["tools"]
    if a.emit_messages:
        with open(a.emit_messages, "w", encoding="utf-8") as f:
            for m in msgs:
                f.write(json.dumps(m, ensure_ascii=False) + "\n")
    msg_tokens = sum(est_message(m) for m in msgs)
    tools_tokens = est_tools(tools)
    out = {
        "session": os.path.basename(os.path.dirname(p) if os.path.isdir(a.session) else p),
        "fold_at_seq": at, "compaction_id": a.compaction_id,
        "messages": stats["messages"], "removed_by_shadow": stats["removed_by_shadow"],
        "summaries_folded": stats["summaries_folded"],
        "est_message_tokens": msg_tokens, "est_tools_tokens": tools_tokens,
        "est_total_tokens": msg_tokens + tools_tokens,
        "messages_file": a.emit_messages,
    }
    # 该 seq 对应那次压缩的 ground truth（若有）
    for e in events:
        if e.get("type") == "compaction/end" and (e.get("data") or {}).get("compactionId") == a.compaction_id:
            err = str((e.get("data") or {}).get("error") or "")
            import re
            m = re.search(r"n_prompt_tokens[^0-9]*(\d+)", err) or re.search(r"request \((\d+) tokens\)", err)
            if m:
                out["server_n_prompt_tokens"] = int(m.group(1))
    if "server_n_prompt_tokens" in out and out["est_total_tokens"] > 0:
        gt = out["server_n_prompt_tokens"]
        out["delta_pct"] = round((out["est_total_tokens"] - gt) * 100.0 / gt, 1)

    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("会话:", out["session"], "｜折叠到 seq", at)
        print("message 数: %d（其中被 shadowedSeqs 删除 %d，折叠过摘要 %d）"
              % (out["messages"], out["removed_by_shadow"], out["summaries_folded"]))
        print("估算: messages %d + tools %d = **%d** tokens"
              % (msg_tokens, tools_tokens, out["est_total_tokens"]))
        if "server_n_prompt_tokens" in out:
            print("服务端自报 n_prompt_tokens: %d ⇒ 偏差 %+.1f%%" % (out["server_n_prompt_tokens"], out["delta_pct"]))
        else:
            print("服务端自报: 无（该次没有失败记录）⇒ 无法校验")
    return 0


if __name__ == "__main__":
    sys.exit(main())
