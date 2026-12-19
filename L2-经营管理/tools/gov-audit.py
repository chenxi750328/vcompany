#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""治理开销（GOV）体检：这 3 成到底在干什么、哪些是必要的、哪些是浪费。

总裁 2026-11-26：「请示、答复、派单、交接、巡查这 6 成到底是否合理，具体在搞啥，有没有浪费」。

输入 /tmp/turns.jsonl
输出 /tmp/gov.json

判据（先定后算）：
  浪费项 1 巡检/唤醒轮   —— 首条消息是「巡检/巡查/唤醒/任务到期/在，手上是」：产出常是一行报到，
                            却要装 1M+ 上下文；这类本可零成本路径（探针/脚本）。
  浪费项 2 裁决往返过多 —— 同一张 DEC 单 ≥10 轮：每轮重述同一背景。
  浪费项 3 单轮超长     —— 一轮 ≥30 次模型调用：中途失败整轮重来，工具结果全留在上下文里。
  浪费项 4 压缩重放     —— 首条消息是压缩检查点：要重读一遍才能接上。
"""

import collections, json, statistics
# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

AP = _UP()
AP.add_argument('--turns', default='/tmp/turns.jsonl')
AP.add_argument('--out', default='/tmp/gov.json')
a = AP.parse_args()

turns = [json.loads(l) for l in open(a.turns, encoding='utf-8')]
TOT = sum(t['tok'] for t in turns) or 1


def main(t):
    tn = t.get('tsk_n') or {}
    return max(t['tsk'], key=lambda x: (tn.get(x, 1), x)) if t['tsk'] else None


def block(ts):
    ts = list(ts)
    if not ts:
        return {'turns': 0, 'tok_b': 0, 'pct': 0, 'avg_m': 0, 'tool_med': 0}
    tok = sum(t['tok'] for t in ts)
    return {'turns': len(ts), 'tok_b': round(tok / 1e9, 3), 'pct': round(100 * tok / TOT, 1),
            'avg_m': round(tok / len(ts) / 1e6, 2),
            'tool_med': statistics.median(t['tool_total'] for t in ts)}


def first(t):
    return t.get('first_user_text') or ''


gov = [t for t in turns if (main(t) or '').startswith(('TSK-GRV', 'TSK-DEC'))]
dec = collections.defaultdict(lambda: {'n': 0, 'tok': 0})
for t in turns:
    m = main(t)
    if m and m.startswith('TSK-DEC'):
        dec[m]['n'] += 1
        dec[m]['tok'] += t['tok']

wake = [t for t in turns if any(k in first(t) for k in
        ('巡检', '巡查', '唤醒', '[SCHEDULE REMINDER', '任务到期', '在，手上是'))]
dec_over = [(m, v) for m, v in dec.items() if v['n'] >= 10]
longt = [t for t in turns if t['req'] >= 30]
comp = [t for t in turns if first(t).startswith('This is an automatically generated checkpoint')]
notool = [t for t in turns if t['tool_total'] == 0]
taskt = [t for t in turns if main(t)]
notask = [t for t in turns if not main(t)]

out = {
    'total_b': round(TOT / 1e9, 3),
    'task_turns': {'n': len(taskt), **block(taskt)},
    'no_task_turns': {'n': len(notask), **block(notask)},
    'gov': {**block(gov), 'tasks': len(dec)},
    'items': [
        {'id': '巡检/唤醒轮', **block(wake),
         'req': sum(t['req'] for t in wake),
         'cny': round(sum(t['hit']/1e6*0.0256 + t['miss']/1e6*1.372 + t['out']/1e6*5.164 for t in wake), 0),
         'why': '2497 次调用 / 只占全窗口 6.3%、¥41。85% 真跑了 bash、54 轮报异常、93 轮产出巡查交付；'
                '纯「报一句正常」只有 13 轮。⇒ 结论反转：唤醒不是浪费大头，真问题在 TASK 干活本身。'},
        {'id': '裁决往返 ≥10 轮的单', 'turns': sum(v['n'] for _, v in dec_over),
         'tok_b': round(sum(v['tok'] for _, v in dec_over) / 1e9, 3),
         'pct': round(100 * sum(v['tok'] for _, v in dec_over) / TOT, 1),
         'avg_m': round(sum(v['tok'] for _, v in dec_over) / max(1, sum(v['n'] for _, v in dec_over)) / 1e6, 1),
         'avg_per_task_m': round(statistics.mean(v['tok'] for _, v in dec_over) / 1e6, 1),
         'tasks': len(dec_over),
         'why': '每轮把同一段背景重述一遍再问一次；平均 %d 轮/单。一次请示把「选项+影响+建议+默认」给全就能压到 2–3 轮。'
                % round(statistics.mean(v['n'] for _, v in dec_over))},
        {'id': '单轮超长（≥30 次调用）', **block(longt),
         'why': '一轮里连干几十步：中途任何一步失败，整轮重来，之前的工具结果全留在上下文里再付一次钱。'},
        {'id': '压缩后重放轮', **block(comp),
         'why': '压缩丢掉细节 ⇒ 这一轮要把丢掉的重新读一遍才能接上（未做配对实验，仅线索）。'},
    ],
    'notool': block(notool),
    'dec_top': [[m, v['n'], round(v['tok'] / 1e6, 1)] for m, v in
                sorted(dec.items(), key=lambda kv: -kv[1]['tok'])[:8]],
    'note': 'GOV=主单为 TSK-GRV/TSK-DEC 的轮。四类浪费项可重叠，不能相加。',
}
json.dump(out, open(a.out, 'w'), ensure_ascii=False, indent=1)
print(json.dumps({k: out[k] for k in ('task_turns', 'no_task_turns', 'gov')}, ensure_ascii=False))
for it in out['items']:
    print('%-20s 轮%5d %.3fB %5.1f%% 均值%5.2fM' % (it['id'], it['turns'], it['tok_b'], it['pct'], it['avg_m']))
