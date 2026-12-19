#!/usr/bin/env python3
"""陈方瑟 2026-11-30：ag-chat 溯源普查重算（陈方弦 §四 两礼落地）
A 引对方紧邻来信 / B 引真实但非紧邻（quote_miss 族，含合法迟答）/ C dangling / D 非chat_id锚点 / E 无对方来信可链
口径：按 chat_id 去重（与 02:15 原普查 5246/1190 同粒度），抬头=该 chat 首行正文。
"""
import json, re, sys
from collections import Counter, defaultdict

path = sys.argv[1] if len(sys.argv) > 1 else 'data/dispatch/chats.jsonl'
rows = []
for l in open(path, encoding='utf-8'):
    l = l.strip()
    if not l:
        continue
    try:
        d = json.loads(l)
    except Exception:
        continue
    if isinstance(d, dict):
        rows.append(d)

all_ids = {r.get('chat_id') for r in rows if isinstance(r.get('chat_id'), str)}
print(f"总行 {len(rows)} | 唯一 chat_id {len(all_ids)}")

groups = defaultdict(list)
for idx, r in enumerate(rows):
    cid = r.get('chat_id')
    if isinstance(cid, str):
        groups[cid].append((idx, r))

def body(r):
    t = r.get('text')
    if isinstance(t, str) and t:
        return t
    t = r.get('reply')
    if isinstance(t, str):
        return t
    return ''

pat_cite = re.compile(r'\s*基于[：:]\s*(\S+)')
pat_cid = re.compile(r'^chat-\d{8}-\d{6}-[0-9a-f]{6}$')

pop = []
for cid, lst in groups.items():
    m = pat_cite.match(body(lst[0][1]))
    if m:
        pop.append((cid, m.group(1), lst[0][0], lst[0][1].get('from'), lst[0][1].get('to')))
print(f"普查群（chat_id 首行带抬头）= {len(pop)}")

A, B, C, D, E = [], [], [], [], []
for cid, anchor, first_idx, fr, to in pop:
    if not pat_cid.match(anchor):
        D.append((cid, anchor))
        continue
    if anchor not in all_ids:
        C.append((cid, anchor, fr, to))
        continue
    prev = None
    for idx, r in enumerate(reversed(rows[:first_idx])):
        r = rows[first_idx - 1 - idx]
        if r.get('from') == to and r.get('to') == fr:
            prev = r.get('chat_id')
            break
    if prev == anchor:
        A.append(cid)
    elif prev is not None:
        B.append((cid, anchor, prev, fr, to))
    else:
        E.append((cid, anchor, fr, to))

assert len(A) + len(B) + len(C) + len(D) + len(E) == len(pop), "分桶总和 != 普查群"
print(f"A 链接对方紧邻来信      = {len(A)}")
print(f"B 引真实但非紧邻(quote_miss族) = {len(B)}")
for cid, anchor, prev, fr, to in B[:10]:
    print(f"   {fr}→{to} 本chat={cid} 引={anchor} 对方紧邻={prev}")
print(f"C dangling             = {len(C)}")
for cid, anchor, fr, to in C:
    print(f"   {fr}→{to} 本chat={cid} 引={anchor}")
print(f"D 非chat_id锚点        = {len(D)}  构成: {Counter(a for _, a in D).most_common(15)}")
print(f"E 无对方来信可链       = {len(E)}")
for cid, anchor, fr, to in E[:5]:
    print(f"   {fr}→{to} 本chat={cid} 引={anchor}")
