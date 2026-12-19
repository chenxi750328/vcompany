#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""逐 FT / 逐 TASK 明细：每个域、每张单的钱花在「请求数」还是「每次请求的上下文」上。

总裁 2026-11-26：「按照分类后的 FT 和 TASK 里粒度的开销，一个一个详细分析」。

口径与 §10/§11 完全同源：
  /tmp/turn-bucket.jsonl（tools/attrib-ft.py 产出）= 逐轮归因结果
  FT 行   = 归到该桶的全部轮（含 L2/L3），合计与 §10 一模一样
  TASK 行 = 主单=该单的轮
  每请求K = tokens / 请求数 → 这就是「底座」：instructions+规则+skills+摘要+工具结果
输出 /tmp/ftdetail.json、/tmp/taskdetail.json
"""
import collections, json

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

AP = _UP()
AP.add_argument('--turns', default='/tmp/turns.jsonl')
AP.add_argument('--bucket', default='/tmp/turn-bucket.jsonl')
AP.add_argument('--ft', default='/tmp/ft.json')
AP.add_argument('--top', type=int, default=25)
AP.add_argument('--out-ft', default='/tmp/ftdetail.json')
AP.add_argument('--out-task', default='/tmp/taskdetail.json')
a = AP.parse_args()

turns = [json.loads(l) for l in open(a.turns, encoding='utf-8')]
attr = {(r['sid'], r['turn']): r for r in (json.loads(l) for l in open(a.bucket, encoding='utf-8'))}
FT = json.load(open(a.ft, encoding='utf-8'))
TOT = sum(t['tok'] for t in turns) or 1
title = {}
for l in open('/home/cx/dptest/data/task-registry.jsonl', encoding='utf-8'):
    try:
        o = json.loads(l)
    except Exception:
        continue
    tid = o.get('id') or o.get('task_id')
    if tid and o.get('title'):
        title[tid] = o['title']


def summarize(ts):
    ts = list(ts)
    if not ts:
        return {'turns': 0, 'req': 0, 'tok_b': 0, 'pct': 0, 'per_req_k': 0, 'per_turn_m': 0,
                'req_per_turn': 0, 'tools': 0, 'repeat_pct': 0, 'kinds': [], 'seats': []}
    tok = sum(t['tok'] for t in ts)
    req = sum(t['req'] for t in ts)
    tools = sum(t['tool_total'] for t in ts)
    kinds = collections.Counter(t.get('first_user_kind') or '?' for t in ts)
    return {
        'turns': len(ts), 'req': req, 'tok_b': round(tok / 1e9, 3), 'pct': round(100 * tok / TOT, 1),
        'per_req_k': round(tok / req / 1e3, 1) if req else 0,
        'per_turn_m': round(tok / len(ts) / 1e6, 2),
        'req_per_turn': round(req / len(ts), 1),
        'tools': tools,
        'repeat_pct': round(100 * sum(t['tool_repeat'] for t in ts) / max(1, tools), 1),
        'kinds': [[k, round(100 * n / len(ts))] for k, n in kinds.most_common(4)],
        'seats': [k for k, _ in collections.Counter(t['seat'] for t in ts).most_common(4)],
    }


per_bucket = collections.defaultdict(list)
per_task = collections.defaultdict(list)
for t in turns:
    r = attr.get((t['sid'], t['turn']))
    if not r:
        continue
    per_bucket[r['bucket']].append(t)
    if r.get('main'):
        per_task[r['main']].append(t)

ft_rows = []
for row in FT['rows']:
    s = summarize(per_bucket.get(row['id'], []))
    ft_rows.append({'id': row['id'], 'name': row['name'], 'tok_b': row['tok_b'], 'pct': row['pct'], **s,
                    'top': [[x[0], x[1], title.get(x[0], '')[:40]]
                            for x in (FT['top_by_bucket'].get(row['id']) or [])[:3]]})
json.dump({'rows': ft_rows}, open(a.out_ft, 'w'), ensure_ascii=False, indent=1)

rows = []
for tid, ts in sorted(per_task.items(), key=lambda kv: -sum(x['tok'] for x in kv[1]))[:a.top]:
    s = summarize(ts)
    rows.append({'task': tid, 'title': title.get(tid, '(未登记标题)'),
                 'ft': (FT.get('task_bucket') or {}).get(tid, '?'), **s,
                 'days': sorted({t['day'] for t in ts}),
                 'max_req_turn': max(t['req'] for t in ts)})
json.dump({'rows': rows}, open(a.out_task, 'w'), ensure_ascii=False, indent=1)

for r in ft_rows:
    print('%-14s %6.2fB %5.1f%% 轮%4d 请求%6d 每请求%6.1fK 每轮%5.2fM 工具%6d 重复%4.1f%% 首条%s'
          % (r['id'], r['tok_b'], r['pct'], r['turns'], r['req'], r['per_req_k'], r['per_turn_m'],
             r['tools'], r['repeat_pct'], r['kinds'][:2]))
print()
for r in rows:
    print('%-15s %-12s %6.1fM 请求%5d 轮%3d 每请求%5.1fK 每轮%5.2fM 席%d 天%d 峰%3d %s'
          % (r['task'], r['ft'], r['tok_b'] * 1000, r['req'], r['turns'], r['per_req_k'],
             r['per_turn_m'], len(r['seats']), len(r['days']), r['max_req_turn'], r['title'][:34]))
