#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FT 级归因：把窗口内每一「轮」归到 FT 域（不是 TASK 号）。

总裁 2026-11-26 令：「未归类的 一定要归类，如果真无法归到 TASK，也要归因到 FT 级别」。

归因阶梯（每轮必落到一桶，并记录落到了哪一级）：
  L1 轮内有 TASK 号  → 用该 TASK 的标题定桶（多单则均分）
  L2 无 TASK 号      → 用该轮首条 user 文本 + 末条 assistant 文本打分定桶
  L3 仍未命中        → 继承本会话在 L1/L2 里质量最大的桶（同会话上下文继承）
  L4 仍然不行        → UNK（必须给出样本，不许静默）

输入 /tmp/turns.jsonl（tools/usage-turns.py 产出）+ data/ft-registry.json
输出 /tmp/ft.json
"""
import argparse, collections, json, re, sys

AP = argparse.ArgumentParser()
AP.add_argument('--turns', default='/tmp/turns.jsonl')
AP.add_argument('--registry', default='/home/cx/dptest/data/ft-registry.json')
AP.add_argument('--tasks', default='/home/cx/dptest/data/task-registry.jsonl')
AP.add_argument('--out', default='/tmp/ft.json')
a = AP.parse_args()

REG = json.load(open(a.registry, encoding='utf-8'))
BUCKETS = {b['id']: b for b in REG['buckets']}
ORDER = [b['id'] for b in REG['buckets']]
COMPILED = {b['id']: [(re.compile(r), w) for r, w in b['rules']] for b in REG['buckets']}

task_title = {}
for line in open(a.tasks, encoding='utf-8'):
    try:
        o = json.loads(line)
    except Exception:
        continue
    tid = o.get('id') or o.get('task_id')
    if tid and o.get('title'):
        task_title[tid] = o['title']


def score(text, skip=()):
    """返回 {bucket: score}；skip 里的桶不参与（用于分级回退）。"""
    sc = collections.Counter()
    if not text:
        return sc
    for bid, rules in COMPILED.items():
        if bid in skip:
            continue
        for rx, w in rules:
            if rx.search(text):
                sc[bid] += w
    return sc


def pick(sc):
    if not sc:
        return None, 0
    best = max(sc.items(), key=lambda kv: (kv[1], -ORDER.index(kv[0])))
    return best[0], best[1]


# 1) TASK → 桶（按标题打分；命中不了就按任务号前缀兜底）
task_bucket = {}
task_why = {}
for tid, title in task_title.items():
    bid, s = pick(score(title))
    if tid.startswith('TSK-GRV') and s < 3:
        bid = 'GOV'          # 值班/巡查类的长期职责单：本身就是流程开销
    if tid.startswith('TSK-DEC') and bid in ('FIRE',) and s < 3:
        bid = 'GOV'
    if bid is None:
        # 兜底：按任务号大类，避免「一条都不落」
        if tid.startswith('TSK-GRV'):
            bid, s = 'GOV', 0
        elif tid.startswith('TSK-DEC'):
            bid, s = 'GOV', 0
        else:
            bid, s = 'UNK', 0
    task_bucket[tid] = bid
    task_why[tid] = (title, s)

# 2) 逐轮归因
turns = [json.loads(l) for l in open(a.turns, encoding='utf-8')]
by_bucket = collections.defaultdict(lambda: {'tok': 0, 'req': 0, 'turns': 0, 'tools': 0, 'repeat': 0, 'errs': 0,
                                            'tok_direct': 0, 'turns_direct': 0})
level = collections.Counter(); level_tok = collections.Counter()
unk_samples = []
gov_split = collections.Counter()
gov_split_inherit = collections.Counter()
sess_mass = collections.defaultdict(collections.Counter)

per_turn_rows = []
for t in turns:
    txt = (t.get('first_user_text') or '') + '\n' + (t.get('last_text') or '')
    bid = None; lv = None
    # 归属依据 = 该轮 user 消息 + assistant 回复里出现的 TASK 号，取出现最多的那张（主单）。
    # 不用「只看首条消息」——长会话里单号在派单时写过，后续轮模型在回复里会再带出来，
    # 首条消息不重复写单号不代表这轮不干这张单（总裁 2026-11-26 追问「交付/汇报不可能不关联 TASK」后修正）。
    if t['tsk']:
        tn = t.get('tsk_n') or {}
        main = max(t['tsk'], key=lambda x: (tn.get(x, 1), x))
        bid = task_bucket.get(main, 'UNK')
        lv = 'L1-TASK'
    else:
        main = None
    if bid is None:
        b2, s2 = pick(score(txt))
        if b2 and s2 >= 2:
            bid, lv = b2, 'L2-关键词'
    if bid is None or bid == 'UNK':
        # L3：会话上下文继承（用本会话已归因质量最大的桶）
        mass = sess_mass[t['sid']]
        if mass:
            bid = mass.most_common(1)[0][0]
            lv = 'L3-会话继承'
        else:
            bid, lv = 'UNK', 'L4-未识别'
    if bid == 'UNK' and lv != 'L4-未识别':
        lv = 'L4-未识别'
    if bid == 'GOV' and lv == 'L3-会话继承':
        gov_split_inherit['继承（同会话上下文）'] += t['tok']
    elif bid == 'GOV':
        if main and main.startswith('TSK-GRV'):
            gov_split['GRV 值班/巡查单'] += t['tok']
        elif main and main.startswith('TSK-DEC'):
            gov_split['DEC 裁决流转单'] += t['tok']
        else:
            gov_split['无单号/其他 GOV 轮' if main is None else '其他被判 GOV 的 TASK'] += t['tok']
    per_turn_rows.append({'sid': t['sid'], 'turn': t['turn'],
                          'main': main if lv == 'L1-TASK' else None,
                          'bucket': bid, 'level': lv})
    rec = by_bucket[bid]
    rec['tok'] += t['tok']; rec['req'] += t['req']; rec['turns'] += 1
    rec['tools'] += t['tool_total']; rec['repeat'] += t['tool_repeat']; rec['errs'] += t['err_hits']
    if lv != 'L3-会话继承':
        rec['tok_direct'] += t['tok']; rec['turns_direct'] += 1
    level[lv] += 1; level_tok[lv] += t['tok']
    sess_mass[t['sid']][bid] += t['tok']
    if bid == 'UNK' and len(unk_samples) < 15:
        unk_samples.append({'sid': t['sid'], 'day': t['day'], 'turn': t['turn'], 'tok': t['tok'],
                            'first': (t.get('first_user_text') or '')[:160]})

tot_tok = sum(r['tok'] for r in by_bucket.values()) or 1
tot_turns = sum(r['turns'] for r in by_bucket.values()) or 1
rows = []
for bid in ORDER:
    if bid not in by_bucket:
        continue
    r = by_bucket[bid]
    rows.append({'id': bid, 'name': BUCKETS[bid]['name'], 'tok_b': round(r['tok'] / 1e9, 3),
                 'pct': round(100 * r['tok'] / tot_tok, 1), 'turns': r['turns'],
                 'pct_turns': round(100 * r['turns'] / tot_turns, 1), 'req': r['req'],
                 'req_per_turn': round(r['req'] / r['turns'], 1) if r['turns'] else 0,
                 'tools': r['tools'], 'tool_repeat': r['repeat'],
                 'repeat_pct': round(100 * r['repeat'] / r['tools'], 1) if r['tools'] else 0,
                 'errs': r['errs'],
                 'tok_direct_b': round(r['tok_direct'] / 1e9, 3),
                 'pct_direct': round(100 * r['tok_direct'] / tot_tok, 1),
                 'inherit_pct': round(100 * (r['tok'] - r['tok_direct']) / tot_tok, 1)})

# 3) 每个桶里 token 最大的 TASK（供报告展示「钱花在哪张单」）
bucket_top = collections.defaultdict(collections.Counter)
_tok = {(t['sid'], t['turn']): t['tok'] for t in turns}
for row in per_turn_rows:
    if not row.get('main'):
        continue
    bucket_top[row['bucket']][row['main']] += _tok.get((row['sid'], row['turn']), 0)
top_by_bucket = {k: [[tid, round(v / 1e6, 1), task_title.get(tid, '(无标题)')] for tid, v in c.most_common(5)]
                 for k, c in bucket_top.items()}

out = {'window': '2026-11-22~2026-11-26', 'total_b': round(tot_tok / 1e9, 3), 'total_turns': tot_turns,
       'rows': rows,
       'level': [[k, level[k], round(level_tok[k] / tot_tok * 100, 1)] for k, _ in level.most_common()],
       'top_by_bucket': top_by_bucket,
       'gov_split': [[k, round(v / 1e9, 3), round(100 * v / tot_tok, 1)] for k, v in gov_split.most_common()],
       'gov_split_inherit': [[k, round(v / 1e9, 3), round(100 * v / tot_tok, 1)] for k, v in gov_split_inherit.most_common()], 'unk_samples': unk_samples,
       'tasks_mapped': len(task_bucket),
       'task_bucket': task_bucket,
       'tasks_unk': [x for x, b in task_bucket.items() if b == 'UNK'][:10],
       'method': '轮=data.turn 归并；TASK→桶按 task-registry 标题打分，一轮提到多张单时归「主单」（提到次数最多那张）；无 TASK 轮按首条 user+末条 assistant 文本打分（阈值 2 分）；'
                 '再不中就继承同会话质量最大的桶；最后落 UNK 并列样本。'}
json.dump(out, open(a.out, 'w'), ensure_ascii=False, indent=1)
with open('/tmp/turn-bucket.jsonl', 'w', encoding='utf-8') as f:
    for row in per_turn_rows:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')

for r in rows:
    print('%-14s %6.3fB %5.1f%% 轮%5d(%4.1f%%) 请求%6d 每轮%5.1f 工具%6d 重复%4.1f%% 失败%4d'
          % (r['id'], r['tok_b'], r['pct'], r['turns'], r['pct_turns'], r['req'], r['req_per_turn'],
             r['tools'], r['repeat_pct'], r['errs']))
if out['tasks_unk']:
    print('TASK 未映射示例:', out['tasks_unk'])
