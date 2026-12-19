#!/usr/bin/env python3
"""陈方瑟 2026-11-30 v2：ag-chat 溯源普查拆分（search 口径 + 名字归一）
口径锁定：
  每条台账行（同一 chat_id 取首次出现行）正文内：
  P1 = 首个 基于[：:]<chat-id 模式> 引用  → 核心桶 C(dangling)/A(紧邻)/B(指向别封)
  P2 = 无 P1 时，首个 基于[：:]<非chat-id> 引用 → D 桶（细分）
  名字归一：roster.json 的 ag_id ↔ 中文名 + 陈小九-VP 变体；未知名保持原值
"""
import json, re
from collections import Counter, defaultdict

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

roster = json.load(open('config/dispatch/roster.json', encoding='utf-8'))
rs = json.dumps(roster, ensure_ascii=False)
name_map = {}
for ag in re.findall(r'"(chen[a-z]+)"', rs):
    for cn in re.findall(r'"(陈[一-鿿]{1,3})"', rs):
        pass
# 显式对（roster 里 ag_id 与中文名成对出现；按顺序配对不可靠，改用已知编制对）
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
unknown = set()
def norm(v):
    if v is None: return None
    v = str(v)
    if v in canon: return canon[v]
    unknown.add(v)
    return v

all_ids = {r.get('chat_id') for r in rows if isinstance(r.get('chat_id'), str)}
first_seen = {}
for idx, r in enumerate(rows):
    cid = r.get('chat_id')
    if isinstance(cid, str) and cid not in first_seen:
        first_seen[cid] = idx

RE_CHAT = re.compile(r'基于[：:]\s*(chat-\d{8}-\d{6}-[0-9a-f]{6})')
RE_OTHER = re.compile(r'基于[：:]\s*([^\s（(：:]+)')

groups = defaultdict(list)
for idx, r in enumerate(rows):
    cid = r.get('chat_id')
    if isinstance(cid, str):
        groups[cid].append((idx, r))

def body_of(cid):
    parts = []
    for idx, r in groups[cid]:
        for k in ('text', 'reply'):
            t = r.get(k)
            if isinstance(t, str) and t:
                parts.append(t)
    return '\n'.join(parts)

A, B, C, D, E = [], [], [], [], []
for cid, i in first_seen.items():
    body = body_of(cid)
    m1 = RE_CHAT.search(body)
    r0 = rows[i]
    fr, to = norm(r0.get('from')), norm(r0.get('to'))
    if m1:
        anchor = m1.group(1)
        if anchor not in all_ids:
            C.append((cid, anchor, r0.get('from'), r0.get('to')))
            continue
        prev = None
        for j in range(i - 1, -1, -1):
            if norm(rows[j].get('from')) == to and norm(rows[j].get('to')) == fr:
                prev = rows[j].get('chat_id')
                break
        if prev == anchor:
            A.append(cid)
        elif prev is not None:
            B.append((cid, anchor, prev, r0.get('from'), r0.get('to')))
        else:
            E.append((cid, anchor, r0.get('from'), r0.get('to')))
    else:
        m2 = RE_OTHER.search(body)
        if m2:
            D.append((cid, m2.group(1)))
        # 无 基于 引用 → 不在普查群

pop = len(A) + len(B) + len(C) + len(D) + len(E)
print(f"总行 {len(rows)} | 唯一 chat_id {len(all_ids)} | 普查群(含 基于 引用) = {pop}")
print(f"A 链接对方紧邻来信          = {len(A)}")
print(f"B 引真实但非紧邻(指向别封族) = {len(B)}")
for cid, anchor, prev, fr, to in B[:8]:
    print(f"   {fr}→{to} 本={cid} 引={anchor} 对方紧邻={prev}")
print(f"C dangling                  = {len(C)}")
for cid, anchor, fr, to in C:
    print(f"   {fr}→{to} 本={cid} 引={anchor}")
print(f"D 非chat_id锚点             = {len(D)}")
cnt = Counter(a for _, a in D)
print(f"   构成: {cnt.most_common(15)}")
print(f"E 无对方来信可链            = {len(E)}")
for cid, anchor, fr, to in E[:5]:
    print(f"   {fr}→{to} 本={cid} 引={anchor}")
print(f"未知名字(未归一) = {sorted(unknown)}")
