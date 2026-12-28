#!/usr/bin/env python3
"""会话间消息闸门：发之前先过这道，把「ACK 往返 / 重复 / 刷屏」挡在发送端。

背景（总裁 2026-11-22 13:11）：「会话间的消息还是这么多，没减下来，昨天讨论的东西都没落地么」
  实测：当日 session_send 221 次，峰值 81 次/小时；其中 96% 来自两条链路（VP 109 + DP 104）
⇒ 结论：只有口头共识、没有闸门 ⇒ 行为不变。本工具就是把"共识"变成"闸门"。

用法（发送前调用；退出码 0=可发，2=拦截）：
    python3 tools/session-msg-gate.py --from f601be3a --to f610f467 --text "…"
    python3 tools/session-msg-gate.py --from f601be3a --to f610f467 --text "…" --task-id TSK-DEC-0417
    python3 tools/session-msg-gate.py --stats            # 看当日发送量与拦截统计

三条判据（都能机械判，不靠自觉）：
    R1 纯 ACK：短（去空白 <160 字）＋ 命中 ACK 词表 ＋ 无 task_id/无数字/无路径 ⇒ 拦截
       （总裁 2026-11-22 12:45 原话：「同一问题我答过之后，你只回 ACK:<关键词>」——ACK 是允许的，
         但**必须带一个关键词**；空 ACK 和"收到/明白"这类没有信息量的往返才是被拦的对象）
    R2 重复：同 (from,to,正文哈希) 在 --dedupe-minutes（默认 60）内出现过 ⇒ 拦截
    R3 配额：同一 from 在 1 小时内通过数 ≥ --hourly-quota（默认 20）⇒ 拦截，要求合并成批报

台账：reports/session-msg-gate.jsonl（append-only；被拦的也记，便于复盘）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "reports", "session-msg-gate.jsonl")

ACK_WORDS = ("收到", "确认", "明白", "已阅", "同意", "了解", "好的", "ack", "ok")
# 带这些内容就不算"空 ACK"：任务号 / 数字 / 路径 / 裁决 id / 明确结论词
HAS_SUBSTANCE = re.compile(
    r"(TSK-[A-Z0-9-]+|RUL-[A-Z0-9-]+|WO-[A-Z0-9-]+|/[\w./-]{4,}|\d|\bACK:)", re.IGNORECASE
)
KEYWORD_ACK = re.compile(r"ACK\s*[:：]\s*\S+", re.IGNORECASE)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def digest(sender: str, target: str, text: str) -> str:
    h = hashlib.sha256()
    h.update(f"{sender}|{target}|{normalize(text)}".encode("utf-8"))
    return h.hexdigest()[:16]


def load_rows() -> list[dict]:
    if not os.path.exists(LEDGER):
        return []
    rows = []
    with open(LEDGER, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def append_row(row: dict) -> None:
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def is_empty_ack(text: str, task_id: str | None) -> tuple[bool, str]:
    body = normalize(text)
    if task_id:
        return False, "带 task_id"
    if KEYWORD_ACK.search(body):
        return False, "ACK 带关键词"
    if HAS_SUBSTANCE.search(body):
        return False, "含数字/任务号/路径"
    if len(body) >= 160:
        return False, "长度够（≥160 字）"
    low = body.lower()
    if any(w in low for w in ACK_WORDS):
        return True, f"空 ACK（{len(body)} 字，无 task_id/数字/路径/关键词）"
    if len(body) < 40:
        return True, f"过短且无信息量（{len(body)} 字）"
    return False, "有内容"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="sender", default="")
    ap.add_argument("--to", dest="target", default="")
    ap.add_argument("--text", default="")
    ap.add_argument("--task-id", default="")
    ap.add_argument("--dedupe-minutes", type=int, default=60)
    ap.add_argument("--hourly-quota", type=int, default=20)
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="只判不记账")
    args = ap.parse_args()

    now = time.time()
    rows = load_rows()

    if args.stats:
        day_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        today = [r for r in rows if r.get("ts", 0) >= day_start]
        passed = [r for r in today if r.get("verdict") == "allow"]
        blocked = [r for r in today if r.get("verdict") == "block"]
        per_sender: dict[str, int] = {}
        for r in passed:
            per_sender[r.get("from", "?")] = per_sender.get(r.get("from", "?"), 0) + 1
        print(f"今日过闸 {len(passed)} 条｜拦截 {len(blocked)} 条")
        for sid, n in sorted(per_sender.items(), key=lambda kv: -kv[1]):
            print(f"  发出方 {sid}: {n} 条")
        for r in blocked[-10:]:
            print(f"  拦截 {r.get('reason')}  ← {normalize(r.get('excerpt', ''))[:60]}")
        return 0

    if not args.sender or not args.target or not args.text:
        print("用法：--from <sid> --to <sid> --text \"…\"（或 --stats）", file=sys.stderr)
        return 1

    verdict, reason = "allow", "通过"

    empty_ack, why = is_empty_ack(args.text, args.task_id or None)
    if empty_ack:
        verdict, reason = "block", f"R1 {why}"

    if verdict == "allow":
        d = digest(args.sender, args.target, args.text)
        window = now - args.dedupe_minutes * 60
        for r in rows:
            if r.get("verdict") != "allow":
                continue
            if r.get("ts", 0) < window:
                continue
            if r.get("hash") == d:
                verdict, reason = "block", f"R2 与 {args.dedupe_minutes} 分钟前的消息同文（hash={d}）"
                break

    if verdict == "allow":
        hour_ago = now - 3600
        sent = [r for r in rows if r.get("verdict") == "allow" and r.get("from") == args.sender and r.get("ts", 0) >= hour_ago]
        if len(sent) >= args.hourly_quota:
            verdict, reason = "block", f"R3 近 1 小时已发 {len(sent)} 条 ≥ 配额 {args.hourly_quota}（要求合并成批报）"

    row = {
        "ts": now,
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "from": args.sender,
        "to": args.target,
        "task_id": args.task_id,
        "hash": digest(args.sender, args.target, args.text),
        "verdict": verdict,
        "reason": reason,
        "chars": len(normalize(args.text)),
        "excerpt": normalize(args.text)[:120],
    }
    if not args.dry_run:
        append_row(row)

    tag = "✅ 可发" if verdict == "allow" else "⛔ 拦截"
    print(f"{tag}｜{reason}")
    if verdict != "allow":
        print("建议：并入下一次批报（一条消息承载多个结论），或补 task_id / 具体数字 / 结论词")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
