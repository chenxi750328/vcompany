#!/usr/bin/env python3
"""msg-budget.py —— 会话间消息频度守卫（回应总裁"控制消息频度"）

预算（每小时，可通过环境覆盖）：
  MSG_BUDGET_TOTAL=12   全部会话间消息
  MSG_BUDGET_PEER=6     我发给其他 AG 的
判据：rc=0 在预算内；rc=1 超预算（需先合并/延后发送）；rc=2 用量告警（≥80%）
用法：python3 tools/msg-budget.py [--hours 1] [--quiet]
"""
from __future__ import annotations
import json, os, pathlib, sys, datetime, argparse

MB = pathlib.Path('/home/cx/.dsh-02/storages/session-mail')
ME = os.environ.get('DSH_SESSION_ID', 'session-f601be3a-e19a-4cdd-9925-d5f1dae074d6')
SKIP = {'delivered.jsonl', 'read.jsonl'}


def counts(hours: float):
    now = datetime.datetime.now(datetime.timezone.utc)
    total = peer = 0
    for f in MB.glob('*.jsonl'):
        if f.name in SKIP or f.name.startswith('.'):
            continue
        for line in f.read_text(errors='replace').splitlines():
            try:
                d = json.loads(line)
                t = datetime.datetime.fromisoformat(str(d.get('ts', '')).replace('Z', '+00:00'))
                if t.tzinfo is None:  # 旧信箱条目可能是 naive ⇒ 视为 UTC，避免 aware/naive 相减崩溃
                    t = t.replace(tzinfo=datetime.timezone.utc)
            except Exception:
                continue
            if (now - t).total_seconds() / 3600 > hours:
                continue
            total += 1
            if str(d.get('from')) in (ME, ME.replace('session-', '')):
                peer += 1
    return total, peer


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--hours', type=float, default=1.0)
    ap.add_argument('--quiet', action='store_true')
    a = ap.parse_args()
    total, peer = counts(a.hours)
    bt, bp = int(os.environ.get('MSG_BUDGET_TOTAL', 12)), int(os.environ.get('MSG_BUDGET_PEER', 6))
    rc = 0
    if total > bt or peer > bp:
        rc = 1
    elif total >= bt * 0.8 or peer >= bp * 0.8:
        rc = 2
    if not a.quiet:
        tag = {0: '✅ 在预算内', 1: '❌ 超预算 —— 先合并/延后', 2: '⚠️ 接近预算'}[rc]
        print(f"  近 {a.hours:g} 小时：总计 {total}/{bt} 条，我发出 {peer}/{bp} 条 → {tag}（rc={rc}）")
    return rc


if __name__ == '__main__':
    raise SystemExit(main())
