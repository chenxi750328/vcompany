#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""投递明细 jsonl → 每单汇总 /tmp/task-deliv.json（报告页 §18 读这个文件的完整字段）

为什么要有这一步：report 页要求每行带 rpc/mail/sched/jobs/seats/sessions/days/seat_mix，
只给 {task,deliv} 会在渲染时 KeyError。口径与 usage-deliveries.py 一致：
一条 user/message 携带某 TASK 号且该 TASK 是它的第一个单号 = 一次投递；机制注入不计。

用法：
  python3 tools/usage-deliveries.py --from 2026-11-22 --to 2026-11-26 --out /tmp/deliv-new.jsonl
  python3 tools/usage-deliv-roll.py --jsonl /tmp/deliv-new.jsonl --full /tmp/task-full.json \
      --out /tmp/task-deliv.json
"""
import argparse, collections, json


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--jsonl', default='/tmp/deliv-new.jsonl')
    ap.add_argument('--full', default='/tmp/task-full.json')
    ap.add_argument('--out', default='/tmp/task-deliv.json')
    a = ap.parse_args()

    MECH = {'compact-checkpoint', 'agent-instructions', 'tool-jobs'}
    per = collections.defaultdict(lambda: {'deliv': 0, 'rpc': 0, 'mail': 0, 'sched': 0, 'jobs': 0,
                                           'seats': collections.Counter(), 'sids': set(), 'days': set()})
    for line in open(a.jsonl, encoding='utf-8'):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        k = r.get('kind')
        if k in MECH:
            continue
        if r.get('first_id') != r.get('task'):
            continue                        # 不是「第一单号」⇒ 只是正文里提到，不算投递
        p = per[r['task']]
        p['deliv'] += 1
        if k == 'user:rpc':
            p['rpc'] += 1
        elif k == 'session-mail':
            p['mail'] += 1
        elif k == 'schedule':
            p['sched'] += 1
        if r.get('seat') and r['seat'] != '?':
            p['seats'][r['seat']] += 1
        if r.get('sid'):
            p['sids'].add(r['sid'])
        if r.get('day'):
            p['days'].add(r['day'])

    meta = {}
    try:
        F = json.load(open(a.full, encoding='utf-8'))
        meta = {x['task']: x for x in F.get('rows', [])}
    except Exception:
        pass

    out = []
    for tid, p in sorted(per.items(), key=lambda kv: -kv[1]['deliv']):
        m = meta.get(tid, {})
        out.append({'task': tid, 'title': m.get('title', ''), 'deliv': p['deliv'],
                    'cny': m.get('cny', 0), 'turns': m.get('turns', 0), 'rq': m.get('rq', 0),
                    'seats': len(p['seats']), 'sessions': len(p['sids']), 'days': len(p['days']),
                    'rpc': p['rpc'], 'mail': p['mail'], 'sched': p['sched'], 'jobs': p['jobs'],
                    # 报告页 §18 直接把 seat_mix 当字符串渲染（html.escape），给 dict 会 AttributeError
                    'seat_mix': ' / '.join('%s %d' % (k, v) for k, v in p['seats'].most_common(4)),
                    'kinds': [[k, round(100.0 * p[k] / max(p['deliv'], 1))]
                              for k in ('rpc', 'mail', 'sched') if p[k]]})
    json.dump(out, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False)
    print(json.dumps({'tasks': len(out), 'deliv': sum(x['deliv'] for x in out),
                      'ge20': sum(1 for x in out if x['deliv'] >= 20), 'out': a.out},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
