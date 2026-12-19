#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rules-context-probe.py —— 实测「各 AG 的 context 里到底有没有这些守则」。

不做任何文件推理：直接问 AG「你系统提示里【通用规则】段里有哪些规则 id」，
按它自己报出来的 id 记账。这才叫 context 层面的检查结果。

落 reports/rules-context-probes.jsonl（append-only，同 ag 最后一行是真值）
rules-effectiveness.py 会把这里的命中算进「实测 context」。

用法：
  python3 tools/rules-context-probe.py --ags 陈克劳,陈正飞,陈方思 --timeout 300
  python3 tools/rules-context-probe.py --list      # 看已有实测记录
"""
import argparse, json, os, re, subprocess, sys, datetime

BASE = '/home/cx/dptest'
OUT = f'{BASE}/reports/rules-context-probes.jsonl'
ASK = ("只回答，不要调用任何工具、不要读任何文件。看你自己的系统提示里【通用规则 · 真源 config/rules/ag-rules.md】"
       "那一段（小节名「注册表已批准规则」）：把它里面的规则 id 按顺序抄给我，一行一个，只抄 id（形如 R-xxx / R-LEGACY-xxx），"
       "抄完再写一行 'END=<一共几条>'。如果那一段不存在就只回答 'NO_RULES_SECTION'。")


def probe(seat, timeout):
    # ★ 2026-12-01（TSK-DEL-0888）：--delivery 必填。实测探针要的是**本轮的回答** ⇒ direct
    #   （defer 只会入摘要队列，state=deferred，探针拿不到东西）。
    cmd = [sys.executable, f'{BASE}/tools/ag-chat.py', 'send', '--delivery', 'direct',
           '--to', seat, '--text', ASK, '--wait', str(timeout)]
    env = dict(os.environ, AG_CHAT_STORE=f'{BASE}/data/dispatch/chats.jsonl')
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 60, env=env)
    try:
        d = json.loads((p.stdout or '').strip().splitlines()[-1])
    except Exception:
        return {'seat': seat, 'state': 'parse_error', 'raw': (p.stdout or '')[-200:]}
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ags', default='')
    ap.add_argument('--timeout', type=int, default=300)
    ap.add_argument('--list', action='store_true')
    a = ap.parse_args()
    if a.list:
        if not os.path.exists(OUT):
            print('（无实测记录）'); return 0
        for l in open(OUT, encoding='utf-8'):
            d = json.loads(l)
            print(f"{d['at']}  {d['seat']:<10} {d['state']:<16} ids={len(d.get('found') or [])} {', '.join((d.get('found') or [])[:6])}")
        return 0
    seats = [x.strip() for x in a.ags.split(',') if x.strip()]
    if not seats:
        print('--ags 必填'); return 2
    for seat in seats:
        d = probe(seat, a.timeout)
        reply = d.get('reply_head') or d.get('reply') or ''
        found = re.findall(r'R-(?:LEGACY-\d{3}|\d{3,8})', reply)
        state = d.get('state') or 'unknown'
        rec = {'at': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
               'seat': seat, 'state': state, 'chat_id': d.get('chat_id'),
               'found': sorted(set(found)), 'end_marker': ('END=' in reply) or ('NO_RULES_SECTION' in reply),
               'reply_head': reply[:400]}
        with open(OUT, 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        print(f"{seat:<10} state={state:<14} 报出 {len(rec['found'])} 个 id：{', '.join(rec['found'][:8])}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
