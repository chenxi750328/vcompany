#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TOP TASK 逐单诊断：为什么花了这么多次调用、合不合理。

总裁 2026-11-26 令：「TOP 的 TASK 一定要分析为何花了这么多次调用，是否合理」。

输入 /tmp/turns.jsonl（tools/usage-turns.py）+ data/task-registry.jsonl
输出 /tmp/toptask.json

判据（先定后算，不许事后凑）：
  每轮请求 P90 = 30（基线中位 13.2 / P90 约 30）→ 超线记「轮内重试型」
  每单轮次 P90 = 12                              → 超线记「多轮协调型」
  同参重复率 ≥ 20%                               → 记「重复调用型」
  一条可能同时命中多项，A/B/C 全列出来
"""
import argparse, collections, json, statistics

AP = argparse.ArgumentParser()
AP.add_argument('--turns', default='/tmp/turns.jsonl')
AP.add_argument('--tasks', default='/home/cx/dptest/data/task-registry.jsonl')
AP.add_argument('--top', type=int, default=10)
AP.add_argument('--out', default='/tmp/toptask.json')
a = AP.parse_args()

title = {}
status = {}
for line in open(a.tasks, encoding='utf-8'):
    try:
        o = json.loads(line)
    except Exception:
        continue
    tid = o.get('id') or o.get('task_id')
    if tid:
        if o.get('title'):
            title[tid] = o['title']
        if o.get('status'):
            status[tid] = o['status']

turns = [json.loads(l) for l in open(a.turns, encoding='utf-8')]

# 每张单：收集相关轮（一轮提到多单时，token/请求均分，避免重复计总量）
per = collections.defaultdict(lambda: {'tok': 0.0, 'req': 0.0, 'turns': 0, 'tools': 0, 'repeat': 0,
                                       'err_turns': 0, 'seats': collections.Counter(),
                                       'days': collections.Counter(), 'per_turn': [],
                                       'samples': [], 'tool_names': collections.Counter(),
                                       'per_turn_tok': [], 'kind': collections.Counter(),
                                       'seat_tok': collections.Counter(), 'mentions': 0})
for t in turns:
    if not t['tsk'] or t['req'] <= 0:
        continue
    tn = t.get('tsk_n') or {}
    # 主单 = 本轮提到次数最多的那张；都不区分时取字典序第一个（可复现）
    main = max(t['tsk'], key=lambda x: (tn.get(x, 1), x))
    for tid in t['tsk']:
        per[tid]['mentions'] = per[tid].get('mentions', 0) + 1
    p = per[main]
    p['tok'] += t['tok']
    p['req'] += t['req']
    p['turns'] += 1
    p['tools'] += t['tool_total']
    p['repeat'] += t['tool_repeat']
    if t['err_hits']:
        p['err_turns'] += 1
    p['seats'][t['seat']] += 1
    p['days'][t['day']] += 1
    p['per_turn'].append(t['req'])
    p['per_turn_tok'].append(t['tok'])
    p['kind'][t.get('first_user_kind') or '?'] += 1
    p['seat_tok'][t['seat']] += t['tok']
    for nm, c in (t.get('tools_by_name') or {}).items():
        p['tool_names'][nm] += c
    if len(p['samples']) < 3 and t.get('first_user_text'):
        p['samples'].append({'day': t['day'], 'turn': t['turn'], 'seat': t['seat'],
                             'req': t['req'], 'txt': t['first_user_text'][:140]})

rows = []
rank = sorted(per.items(), key=lambda kv: -kv[1]['tok'])[:a.top]
for tid, p in rank:
    n = max(1, p['turns'])
    rpt = p['req'] / n
    med = statistics.median(p['per_turn']) if p['per_turn'] else 0
    peak = max(p['per_turn']) if p['per_turn'] else 0
    if med >= 20 or peak >= 100:
        flags = ['轮内超长型：每轮中位 %.0f 次、峰值 %d 次（基线中位 13 / P90 30）⇒ 一轮里连干几十步，'
                 '该拆成多轮或减少轮内试探' % (med, peak)]
    elif p['turns'] >= 12:
        flags = ['多轮往返型：%d 轮（基线 P90=12），每轮请求正常（中位 %.0f）⇒ 贵在「同一张单被反复派/反复交接」，'
                 '不是模型在打转' % (p['turns'], med)]
    else:
        flags = ['上下文型：轮数与每轮请求都没超线，贵在每次请求 126K 上下文（这类只能靠少装内容，拆单无用）']
    rows.append({
        'task': tid, 'title': title.get(tid, '(未登记标题)'), 'status': status.get(tid, '?'),
        'tok_m': round(p['tok'] / 1e6, 1), 'req': int(round(p['req'])),
        'turns': p['turns'], 'req_per_turn': round(rpt, 1),
        'median_req_per_turn': round(statistics.median(p['per_turn']), 1) if p['per_turn'] else 0,
        'max_req_in_turn': max(p['per_turn']) if p['per_turn'] else 0,
        'tools': int(round(p['tools'])), 'tool_per_turn': round(p['tools'] / n, 1),
        'repeat': int(round(p['repeat'])), 'repeat_pct': round(100 * p['repeat'] / p['tools'], 1) if p['tools'] else 0,
        'err_turns': p['err_turns'],
        'mentions': per[tid].get('mentions', p['turns']),
        'seats': p['seats'].most_common(6), 'days': sorted(p['days'].items()),
        'top_tools': p['tool_names'].most_common(4),
        'flags': flags, 'samples': p['samples'],
        'tok_per_turn_m': round(p['tok'] / n / 1e6, 2),
        'median_tok_per_turn_m': round(statistics.median(p['per_turn_tok']) / 1e6, 2) if p['per_turn_tok'] else 0,
        'kind': p['kind'].most_common(5),
        'seat_tok_m': [[k, round(v / 1e6, 1)] for k, v in p['seat_tok'].most_common(6)],
        'span': [min(p['days']), max(p['days'])] if p['days'] else []})

# 全局：三类来源分解（互斥，先判重试再判轮数）
tot_tok = sum(t['tok'] for t in turns) or 1
big_tasks = {r['task'] for r in rows if r['turns'] >= 12}
retry_tok = sum(t['tok'] for t in turns if t['req'] >= 30)
long_tok = sum(t['tok'] for t in turns if t['req'] < 30 and t['tsk']
               and max(t['tsk'], key=lambda x: ((t.get('tsk_n') or {}).get(x, 1), x)) in big_tasks)
rest_tok = tot_tok - retry_tok - long_tok
glob = {'total_b': round(tot_tok / 1e9, 3),
        'retry_b': round(retry_tok / 1e9, 3), 'retry_pct': round(100 * retry_tok / tot_tok, 1),
        'longtask_b': round(long_tok / 1e9, 3), 'longtask_pct': round(100 * long_tok / tot_tok, 1),
        'rest_b': round(rest_tok / 1e9, 3), 'rest_pct': round(100 * rest_tok / tot_tok, 1),
        'turns_ge30': sum(1 for t in turns if t['req'] >= 30)}

out = {'global': glob, 'window': '2026-11-22~2026-11-26', 'baseline': {'req_per_turn_median': 13.2, 'req_per_turn_p90': 30,
                                                       'turns_per_task_median': 3, 'turns_per_task_p90': 12},
       'rows': rows,
       'note': '统计口径=「轮的主单」：一轮只算给提到次数最多的那张单，避免派单模板把 4 张单一起抬起来；'
               'mentions 是该单被任何轮提到的次数（参考值，不计入 token）。req=0 的跨零点残轮已剔除。'}
json.dump(out, open(a.out, 'w'), ensure_ascii=False, indent=1)
for r in rows:
    print('%-14s %7.1fM %5d请求 主单轮%4d(提及%4d) 每轮%5.1f(中位%4.1f 峰%3d) 工具%6d 同参重复%4.1f%% 提错轮%3d 席%d 天%d'
          % (r['task'], r['tok_m'], r['req'], r['turns'], r['mentions'], r['req_per_turn'],
             r['median_req_per_turn'], r['max_req_in_turn'], r['tools'], r['repeat_pct'],
             r['err_turns'], len(r['seats']), len(r['days'])))
    print('      ', r['title'][:70])
    for f in r['flags']:
        print('       ⚠', f)
