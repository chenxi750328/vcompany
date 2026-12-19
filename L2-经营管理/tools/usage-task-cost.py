#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TASK 粒度成本归因（可复算版）：会话日志 → reports/task-cost-full.csv + /tmp/task-full.json

为什么重写：原先那套 CSV 是临时脚本算的，代码没留下 ⇒ 数字不可复算、过期后无法刷新
（总裁口径：每个数字都要能复算）。本工具是唯一入口。

计价（元/百万 token，2026-11-26 口径）：
  命中 0.0256 · 未命中 1.372 · 输出 5.164

归因：
  请求 = 一条 assistant/message（= 一次模型调用）
  轮   = 同一个 data.turn（缺 turn 时退化为以请求自身为轮）
  TASK = 该轮内 user 消息与 assistant 回复里出现的 TSK 号，出现次数最多者为主单；
         一个都没有 ⇒ 归入 FT（无单号）
投递（--deliv 复用 tools/usage-deliveries.py 口径）：一条 user/message 携带某 TASK 号即一次投递。

用法：
  python3 tools/usage-task-cost.py --from 2026-11-22 --to 2026-11-26
"""
import argparse, collections, csv, datetime, glob, hashlib, json, os, re, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P_HIT, P_MISS, P_OUT = 0.0256, 1.372, 5.164          # 元 / 百万 token
TSK = re.compile(r'TSK-[A-Z]+-[0-9]{3,}')
CST = datetime.timezone(datetime.timedelta(hours=8))


def load_clones():
    m = {}
    try:
        d = json.load(open(os.path.join(ROOT, 'config/agnet/clones.json'), encoding='utf-8'))
    except Exception:
        return m
    for c in d.get('clones', []):
        for s in [c.get('sid_current')] + [h.get('sid') for h in (c.get('sid_history') or [])]:
            if s:
                m[s] = c.get('seat') or c.get('clone_id')
    return m


def blocks_text(content):
    out = []
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        for it in content:
            if isinstance(it, str):
                out.append(it)
            elif isinstance(it, dict):
                if isinstance(it.get('text'), str):
                    out.append(it['text'])
                elif isinstance(it.get('content'), (str, list)):
                    out.append(blocks_text(it['content']))
    return '\n'.join(x for x in out if x)


def text_of(payload):
    if isinstance(payload, str):
        return payload
    if not isinstance(payload, dict):
        return ''
    m = payload.get('message')
    if isinstance(m, dict):
        t = blocks_text(m.get('content'))
        if t:
            return t
    for k in ('text', 'content', 'prompt'):
        v = payload.get(k)
        if isinstance(v, str):
            return v
        if isinstance(v, list):
            t = blocks_text(v)
            if t:
                return t
    return ''


def ms_of(o):
    t = o.get('time') or 0
    if isinstance(t, str):
        try:
            return datetime.datetime.fromisoformat(t.replace('Z', '+00:00')).timestamp() * 1000
        except Exception:
            return 0
    return t if isinstance(t, (int, float)) else 0


def day_of(ms):
    try:
        return datetime.datetime.fromtimestamp(ms / 1000, CST).strftime('%Y-%m-%d')
    except Exception:
        return ''


def titles():
    t = {}
    p = os.path.join(ROOT, 'data/task-registry.jsonl')
    if not os.path.exists(p):
        return t
    for line in open(p, encoding='utf-8'):
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        tid = e.get('task_id') or e.get('id')
        if tid:
            t[str(tid)] = str(e.get('title') or e.get('subject') or '')[:60]
    return t


SESSION_ROOTS = ('/home/cx/.dsh-02/sessions', '/home/cx/.dsh/sessions')


def session_files():
    """两个 DSH_HOME 都要扫：只扫 0.2 会漏掉 0.x 的会话（实测 47 个文件）。"""
    fs = []
    for root in SESSION_ROOTS:
        fs.extend(glob.glob(root + '/**/session*.jsonl.zstd', recursive=True))
    return fs


def scan(dfrom, dto, clones):
    """按 (sid, turn) 聚合。返回 turns: {(sid,turn): {...}}, deliv: Counter[(task)] etc."""
    turns = {}
    for g in session_files():
        sid = os.path.basename(os.path.dirname(g))
        seat = clones.get(sid, '?')
        try:
            raw = subprocess.run(['zstd', '-dc', g], capture_output=True, timeout=900).stdout
        except Exception:
            continue
        if not raw:
            continue
        for line in raw.splitlines():
            if b'assistant/message' not in line and b'user/message' not in line:
                continue
            if b'TSK-' not in line and b'"usage"' not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            ty = o.get('type')
            d = o.get('data') or {}
            ts = ms_of(o)
            day = day_of(ts)
            if day and (day < dfrom or day > dto):
                continue
            if ty == 'assistant/message':
                u = d.get('usage') or {}
                hit = int(u.get('cacheReadTokens') or 0)
                miss = int(u.get('inputTokens') or 0)
                out = int(u.get('outputTokens') or 0)
                if not (hit or miss or out):
                    continue
                turn = d.get('turn')
                key = (sid, turn if turn is not None else 'x%d' % ts)
                rec = turns.setdefault(key, {'sid': sid, 'seat': seat, 'day': day, 'rq': 0,
                                             'hit': 0, 'miss': 0, 'out': 0,
                                             'ids': collections.Counter(), 'um': 0, 'uh': set()})
                rec['rq'] += 1
                rec['hit'] += hit
                rec['miss'] += miss
                rec['out'] += out
                txt = text_of(d)
                if txt:
                    for t in TSK.findall(txt):
                        rec['ids'][t] += 1
            elif ty == 'user/message':
                turn = d.get('turn')
                key = (sid, turn if turn is not None else 'x%d' % ts)
                rec = turns.setdefault(key, {'sid': sid, 'seat': seat, 'day': day, 'rq': 0,
                                             'hit': 0, 'miss': 0, 'out': 0,
                                             'ids': collections.Counter(), 'um': 0, 'uh': set()})
                rec['um'] += 1
                txt = text_of(d)
                for t in TSK.findall(txt):
                    rec['ids'][t] += 1
                norm = re.sub(r'\s+', ' ', (txt or '').strip())
                rec['uh'].add(hashlib.sha1(norm[:300].encode('utf-8')).hexdigest()[:12])
    return turns


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='dfrom', required=True)
    ap.add_argument('--to', dest='dto', required=True)
    ap.add_argument('--out-json', default='/tmp/task-full.json')
    ap.add_argument('--out-csv', default=os.path.join(ROOT, 'reports/task-cost-full.csv'))
    a = ap.parse_args()

    clones = load_clones()
    TT = titles()
    turns = scan(a.dfrom, a.dto, clones)

    per = collections.defaultdict(lambda: {'cny': 0.0, 'rq': 0, 'turns': 0, 'hit': 0, 'miss': 0,
                                           'out': 0, 'seats': set(), 'days': set(), 'peak': 0,
                                           'dup': 0, 'uh': 0})
    nouser = {'turns': 0, 'rq': 0, 'cny': 0.0, 'tok_b': 0.0}
    for (sid, _t), r in turns.items():
        if not r['rq']:
            continue                      # 只有 user 消息、没有模型调用 ⇒ 不算一轮
        cny = (r['hit'] * P_HIT + r['miss'] * P_MISS + r['out'] * P_OUT) / 1e6
        ids = r['ids']
        tid = ids.most_common(1)[0][0] if ids else None
        r['uh'] = len(r['uh'])
        r['dup'] = max(0, r['um'] - r['uh'])
        if tid is None:
            nouser['turns'] += 1
            nouser['rq'] += r['rq']
            nouser['cny'] += cny
            nouser['tok_b'] += (r['hit'] + r['miss'] + r['out']) / 1e9
            continue
        p = per[tid]
        p['cny'] += cny
        p['rq'] += r['rq']
        p['turns'] += 1
        for k in ('hit', 'miss', 'out'):
            p[k] += r[k]
        p['seats'].add(r['seat'])
        p['days'].add(r['day'])
        pk = (r['hit'] + r['miss']) / r['rq'] / 1000.0
        p['peak'] = max(p['peak'], pk)
        p['uh'] += r['uh']
        p['dup'] += r['dup']

    rows = []
    for tid, p in per.items():
        prompt = p['hit'] + p['miss']
        rows.append({
            'task': tid,
            'title': TT.get(tid, ''),
            'cny': round(p['cny'], 2),
            'rq': p['rq'],
            'turns': p['turns'],
            'rpt': round(p['rq'] / p['turns'], 1) if p['turns'] else 0,
            'peak': round(p['peak'], 1),
            'seats': len(p['seats']),
            'days': len(p['days']),
            'per_req_k': round(prompt / p['rq'] / 1000.0, 1) if p['rq'] else 0,
            'rep_pct': round(100.0 * p['dup'] / (p['uh'] + p['dup']), 1) if (p['uh'] + p['dup']) else 0,
            'hit_m': round(p['hit'] / 1e6, 3),
            'miss_m': round(p['miss'] / 1e6, 3),
            'out_m': round(p['out'] / 1e6, 3),
            'hit_cny': round(p['hit'] * P_HIT / 1e6, 2),
            'miss_cny': round(p['miss'] * P_MISS / 1e6, 2),
            'out_cny': round(p['out'] * P_OUT / 1e6, 2),
        })
    rows.sort(key=lambda x: -x['cny'])
    total = sum(r['cny'] for r in rows) + nouser['cny']

    with open(a.out_json, 'w', encoding='utf-8') as f:
        json.dump({'rows': rows, 'nouser': {k: (round(v, 2) if isinstance(v, float) else v)
                                            for k, v in nouser.items()},
                   'total_cny': round(total, 2),
                   'window': {'from': a.dfrom, 'to': a.dto},
                   'prices': {'hit': P_HIT, 'miss': P_MISS, 'out': P_OUT}}, f, ensure_ascii=False)

    cum = 0.0
    with open(a.out_csv, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['#', 'TASK', '简述', '¥', '累计%', '请求', '轮', '命中M', '未命中M', '输出M',
                    '命中¥', '未命中¥', '输出¥', '请求/轮', '每请求promptK', '席数', '天数', '重复率%'])
        for i, r in enumerate(rows, 1):
            cum += r['cny']
            w.writerow([i, r['task'], r['title'], '%.2f' % r['cny'], '%.1f' % (100 * cum / (total or 1)),
                        r['rq'], r['turns'], r['hit_m'], r['miss_m'], r['out_m'],
                        '%.2f' % r['hit_cny'], '%.2f' % r['miss_cny'], '%.2f' % r['out_cny'],
                        r['rpt'], r['per_req_k'], r['seats'], r['days'], r['rep_pct']])
    print(json.dumps({'window': [a.dfrom, a.dto], 'tasks': len(rows), 'total_cny': round(total, 2),
                      'task_cny': round(sum(r['cny'] for r in rows), 2),
                      'nouser_cny': round(nouser['cny'], 2), 'requests': sum(r['rq'] for r in rows),
                      'turns': sum(r['turns'] for r in rows),
                      'out': a.out_json}, ensure_ascii=False))


if __name__ == '__main__':
    main()
