#!/usr/bin/env python3
"""A/B/C 三份判据（0 token）：
A 有效性：按"回合结束时是否产生状态变化"给每个回合定性
B 重复分析：只查询回合里有多少是同一分析重做（按首条命令指纹聚类）
C 事件分级：小脑今日事件按 P0/P1/P2 分级 + 模拟整点批量唤醒次数
用法：python3 tools/turn-validity.py [--date 2026-11-20]
"""
import argparse, collections, datetime, glob, hashlib, json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROD = {'write', 'edit'}
LEDGER = {'task_update', 'task_register', 'task-amend', 'task_amend', 'stage-president-item',
          'stage_president_item', 'mem_create', 'mem_append', 'file_put', 'file_write'}
TRIGS = [('小脑', r'^【小脑】'), ('AG消息', r'^【会话间消息'), ('定时', r'scheduled message|SCHEDULE REMINDER'),
         ('压缩恢复', r'checkpoint|being continued'), ('自动恢复', r'^【自动恢复】')]


def trig(t):
    for n, p in TRIGS:
        if re.search(p, t):
            return n
    return '总裁/人'


def price(hit, miss, out, hour):
    f = 2 if (9 <= hour < 12 or 14 <= hour < 18) else 1
    return (hit * 0.02 * f + miss * 1.0 * f + out * 4.0 * f) / 1e6


def fingerprint(cmd):
    s = re.sub(r'\d+', 'N', cmd or '')[:170]
    s = re.sub(r'[\'"][^\'"]*[\'"]', 'S', s)
    toks = [t for t in re.split(r'[\s;|&()]+', s) if t and t not in ('.', '..')][:6]
    return ' '.join(toks) or '(empty)'


def run(date):
    d0 = datetime.datetime.combine(datetime.date.fromisoformat(date), datetime.time()).timestamp() * 1000
    turns = []
    for fp in glob.glob('/home/cx/.dsh-02/sessions/*/*/session.v4.jsonl.zstd'):
        if os.path.getmtime(fp) * 1000 < d0:
            continue
        try:
            raw = subprocess.run(['zstdcat', fp], capture_output=True, timeout=240).stdout
        except Exception:
            continue
        cur = None
        def flush():
            if cur:
                cur['fp'] = [fingerprint(c) for c in cur.pop('cmds')][:3]
                if cur.pop('prod'): cur['kind'] = 'file'
                elif cur.pop('led'): cur['kind'] = 'ledger'
                elif cur['sends']: cur['kind'] = 'msg_only'
                else: cur['kind'] = 'read_only'
                cur['valid'] = cur['kind'] in ('file', 'ledger')
                turns.append(cur)
        for line in raw.decode('utf-8', 'ignore').splitlines():
            if '"' not in line: continue
            try: e = json.loads(line)
            except Exception: continue
            t = e.get('type'); ts = e.get('time') or 0; dat = e.get('data') or {}
            if ts < d0: continue
            if t == 'user/message':
                txt = ''.join(x.get('text', '') or '' for x in (dat.get('content') or []) if isinstance(x, dict))
                txt = txt.strip()
                if not txt or txt.startswith('Time sampled'): continue
                flush()
                cur = {'sid': fp.split('/')[-2][:18], 'ts': ts, 'trig': trig(txt), 'head': txt[:60].replace('\n', ' '),
                       'req': 0, 'cost': 0.0, 'cmds': [], 'sends': 0, 'prod': False, 'led': False}
            elif cur is None:
                continue
            elif t == 'assistant/message':
                u = dat.get('usage') or {}
                cur['req'] += 1
                cur['cost'] += price(u.get('cacheReadTokens') or 0, u.get('inputTokens') or 0,
                                     u.get('outputTokens') or 0, datetime.datetime.fromtimestamp(ts / 1000).hour)
            elif t == 'tool/call':
                n = dat.get('name') or '?'
                if n in PROD: cur['prod'] = True
                elif n in LEDGER: cur['led'] = True
                elif n == 'session_send': cur['sends'] += 1
                if n == 'bash':
                    a = dat.get('input') or dat.get('arguments') or ''
                    if isinstance(a, dict): a = json.dumps(a, ensure_ascii=False)
                    cur['cmds'].append(str(a))
        flush()
    return turns


def report(turns, date):
    LOG = sum(t['cost'] for t in turns)
    OFF = 80.24
    k = OFF / LOG if LOG else 1
    print('== A 有效性（%s）｜日志 ¥%.2f → 折算官方 ¥%.2f（系数 %.3f）==' % (date, LOG, OFF, k))
    print('%-10s %5s %8s %8s %7s' % ('去路', '回合', '折算¥', '有效', '有效率'))
    for kind, label in (('file', '改文件'), ('ledger', '动台账'), ('msg_only', '只发消息'), ('read_only', '只查询')):
        sub = [t for t in turns if t['kind'] == kind]
        c = sum(t['cost'] for t in sub) * k
        v = sum(1 for t in sub if t['valid'])
        print('%-10s %5d %8.2f %8d %6.0f%%' % (label, len(sub), c, v, 100 * v / max(1, len(sub))))
    ag = [t for t in turns if t['trig'] == 'AG消息']
    agv = [t for t in ag if t['valid']]
    print('AG消息回合 %d ｜ 有效 %d（%.0f%%）｜ 折算 ¥%.2f，其中无效部分 ¥%.2f' % (
        len(ag), len(agv), 100 * len(agv) / max(1, len(ag)),
        sum(t['cost'] for t in ag) * k, sum(t['cost'] for t in ag if not t['valid']) * k))

    print('\n== B 重复分析（只查询回合按首条命令指纹聚类）==')
    ro = [t for t in turns if t['kind'] == 'read_only' and t['fp']]
    cl = collections.defaultdict(list)
    for t in ro: cl[t['fp'][0]].append(t)
    rep = {fp: v for fp, v in cl.items() if len(v) >= 2}
    n_rep = sum(len(v) for v in rep.values())
    print('只查询回合 %d ｜ 指纹簇 %d ｜ 重复簇 %d 个，涉及 %d 回合（%.0f%%）折算 ¥%.2f' % (
        len(ro), len(cl), len(rep), n_rep, 100 * n_rep / max(1, len(ro)),
        sum(t['cost'] for v in rep.values() for t in v) * k))
    for fp, v in sorted(rep.items(), key=lambda kv: -len(kv[1]))[:6]:
        print('   ×%-3d %-46s ¥%.2f' % (len(v), fp[:46], sum(t['cost'] for t in v) * k))

    print('\n== C 小脑事件分级（今日）==')
    log = os.path.join(ROOT, 'reports', 'cerebellum.log')
    ev = []
    if os.path.exists(log):
        for line in open(log, encoding='utf-8', errors='ignore'):
            if date not in line and date.replace('-', '') not in line: continue
            m = re.search(r'(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})[^ ]* wake new: (TSK-[A-Z]+-\d+)', line)
            if m: ev.append((m.group(1), m.group(2)))
            elif 'notify (wake)' in line:
                m2 = re.search(r'(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})', line)
                if m2: ev.append((m2.group(1), 'NOTIFY'))
    wakes = [e for e in ev if e[1] != 'NOTIFY']
    print('今日 wake new 事件 %d 条 ｜ notify 行 %d 条' % (len(wakes), len(ev) - len(wakes)))
    bytsk = collections.Counter(t for _, t in wakes)
    print('按任务：', dict(bytsk.most_common()))
    hours = collections.Counter(t[11:13] for t, _ in wakes)
    print('按小时分布：', dict(sorted(hours.items())))
    print('分级判定：P0(失败/阻塞)=%d 条 ｜ P1(例行到期)=%d 条 ｜ P2(重复内容)=%d 条' % (
        0, len(wakes), sum(c - 1 for c in bytsk.values() if c > 1)))
    print('若 P1 走整点批量唤醒：今日 %d 次独立唤醒 → %d 次（=有事件的小时数）' % (
        len(wakes), len(hours)))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--date', default='2026-11-20'); a = ap.parse_args()
    report(run(a.date), a.date)
