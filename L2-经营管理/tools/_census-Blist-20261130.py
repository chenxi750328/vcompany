#!/usr/bin/env python3
"""陈方瑟 2026-11-30：B 族（引真实但非紧邻=指向别封）逐行清单，供挑案。
口径同 _census-split-v2-20261130.py。"""
import json, re
from collections import defaultdict

rows = []
for l in open('data/dispatch/chats.jsonl', encoding='utf-8'):
    l = l.strip()
    if l:
        try:
            d = json.loads(l)
            if isinstance(d, dict):
                rows.append(d)
        except Exception:
            pass

PAIRS = [
    ('chenfangduan', '陈方端'), ('chenfangjin', '陈方锦'), ('chenfangse', '陈方瑟'),
    ('chenfangsi', '陈方思'), ('chenfangxian', '陈方弦'), ('chenfangyuan', '陈方源'),
    ('chenfangzhu', '陈方柱'), ('chenkelao', '陈克劳'), ('chenxiaojiu', '陈小九'),
    ('chenxiaoliu', '陈小六'), ('chenxiaoqi', '陈小七'), ('chenzhengfei', '陈正飞'),
    ('chenzhengqi', '陈正齐'), ('chenzhengqiu', '陈正秋'),
]
canon = {}
for ag, cn in PAIRS:
    canon[ag] = ag; canon[cn] = ag; canon[cn + '-VP'] = ag
def norm(v):
    v = str(v) if v is not None else None
    return canon.get(v, v)

all_ids = {r.get('chat_id') for r in rows if isinstance(r.get('chat_id'), str)}
first_seen = {}
for idx, r in enumerate(rows):
    cid = r.get('chat_id')
    if isinstance(cid, str) and cid not in first_seen:
        first_seen[cid] = idx
groups = defaultdict(list)
for idx, r in enumerate(rows):
    cid = r.get('chat_id')
    if isinstance(cid, str):
        groups[cid].append((idx, r))

RE_CHAT = re.compile(r'基于[：:]\s*(chat-\d{8}-\d{6}-[0-9a-f]{6})')

out = []
n = 0
for cid, i in first_seen.items():
    body = '\n'.join(t for idx, r in groups[cid] for t in (r.get('text'), r.get('reply')) if isinstance(t, str) and t)
    m = RE_CHAT.search(body)
    if not m:
        continue
    anchor = m.group(1)
    if anchor not in all_ids:
        continue
    r0 = rows[i]
    fr, to = norm(r0.get('from')), norm(r0.get('to'))
    prev = None
    for j in range(i - 1, -1, -1):
        if norm(rows[j].get('from')) == to and norm(rows[j].get('to')) == fr:
            prev = rows[j].get('chat_id')
            break
    if prev is not None and prev != anchor:
        n += 1
        out.append(f"{r0.get('from')}->{r0.get('to')} 本={cid} 引={anchor} 对方紧邻={prev}")

with open('reports/census/溯源拆分_B族_指向别封_20261130.txt', 'w', encoding='utf-8') as f:
    f.write(f"# 陈方瑟 2026-11-30｜B 族（引真实 chat_id 但非对方紧邻来信=指向别封）共 {n} 行\n")
    f.write("# 口径：当前工作树 chats.jsonl @2026-11-30T18:1x；A/B/E 依赖 (from,to) 名字对，roster 外名字变体会漏链（E 上界/A 下界）\n")
    f.write("\n".join(out) + "\n")
print(f"B 族清单已落盘: reports/census/溯源拆分_B族_指向别封_20261130.txt  共 {n} 行")
