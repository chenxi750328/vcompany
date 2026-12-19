#!/usr/bin/env python3
"""花钱审计：按"回合"给每个会话的有效性/成本记账，并核小脑唤醒有没有产出。

用法：
  python3 tools/cost-audit.py                 # 全部（会话审计 + 小脑唤醒产出率）
  python3 tools/cost-audit.py --sessions      # 只跑会话审计
  python3 tools/cost-audit.py --cerebellum    # 只跑小脑唤醒产出率
  python3 tools/cost-audit.py --date 2026-11-20

产出：
  reports/cost-audit-<date>.jsonl   每个回合一行（可后续任意切片）
  stdout                            汇总表 + 最贵回合 Top15 + 小脑唤醒产出率

口径（写在输出里，避免误读）：
  produced  本回合有 write/edit（真的改了文件）
  msg_only  本回合只发消息/写记忆/上台，没改文件
  read_only 本回合只查询（bash/read/grep），既没改文件也没发消息
  成本      按官方价目表 + 峰谷因子（峰 09-12/14-18 双倍）
"""
import collections
import datetime
import glob
import json
import os
import re
import subprocess
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZSTD = 'zstdcat'

PROD = {'write', 'edit'}
LEDGER = {'session_send', 'mem_append', 'mem_create', 'mem_create', 'file_put', 'file_write',
          'stage-president-item', 'stage_president_item', 'task_register', 'task_update'}
TRIG_PATTERNS = [
    ('小脑', r'^【小脑】'),
    ('AG消息', r'^【会话间消息'),
    ('定时', r'scheduled message|reminders_json'),
    ('自动恢复', r'^【自动恢复】|^【自动恢复'),
    ('压缩恢复', r'checkpoint|This session is being continued'),
]


def trig_kind(t):
    for name, pat in TRIG_PATTERNS:
        if re.search(pat, t):
            return name
    return '总裁/人'


def price(hit, miss, out, hour):
    fk = 2 if (9 <= hour < 12 or 14 <= hour < 18) else 1
    return (hit * 0.02 * fk + miss * 1 * fk + out * 4 * fk) / 1e6


def read_events(fp):
    try:
        raw = subprocess.run([ZSTD, fp], capture_output=True, timeout=180).stdout
    except Exception:
        return []
    out = []
    for line in raw.decode('utf-8', 'ignore').splitlines():
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out


def msg_text(e):
    c = (e.get('data') or {}).get('content')
    t = ''
    if isinstance(c, list):
        for x in c:
            if isinstance(x, dict):
                t += x.get('text', '') or ''
    elif isinstance(c, str):
        t = c
    return t.strip()


def audit_sessions(day0, date_str, workers=None):
    rows = []
    for fp in glob.glob('/home/cx/.dsh-02/sessions/*/*/session.v4.jsonl.zstd'):
        try:
            if os.path.getmtime(fp) * 1000 < day0:
                continue
        except OSError:
            continue
        sid = fp.split('/')[-2]
        cur = None

        def flush():
            if not cur:
                return
            cur['validity'] = ('produced' if cur.pop('_p', False) else
                               'msg_only' if cur.pop('_l', False) else 'read_only')
            rows.append(cur)

        for e in read_events(fp):
            t = e.get('type')
            ts = e.get('time') or 0
            if t == 'turn/start':
                flush()
                cur = None
            elif t == 'user/message' and cur is None and ts >= day0:
                s = msg_text(e)
                if s and not s.startswith('Time sampled'):
                    cur = {'t': ts, 'sid': sid, 'trig': trig_kind(s), 'head': s[:90].replace('\n', ' '),
                           'req': 0, 'hit': 0, 'miss': 0, 'out': 0, 'cost': 0.0, 'tools': collections.Counter()}
            elif ts < day0 or cur is None:
                continue
            elif t == 'assistant/message':
                u = (e.get('data') or {}).get('usage') or {}
                h = u.get('cacheReadTokens') or 0
                m = u.get('inputTokens') or 0
                o = u.get('outputTokens') or 0
                hour = datetime.datetime.fromtimestamp(ts / 1000).hour
                cur['req'] += 1
                cur['hit'] += h
                cur['miss'] += m
                cur['out'] += o
                cur['cost'] += price(h, m, o, hour)
            elif t == 'tool/call':
                n = (e.get('data') or {}).get('name') or '?'
                cur['tools'][n] += 1
                if n in PROD:
                    cur['_p'] = True
                elif n in LEDGER:
                    cur['_l'] = True
        flush()
    # 落盘
    outp = os.path.join(ROOT, 'reports', 'cost-audit-%s.jsonl' % date_str)
    with open(outp, 'w', encoding='utf-8') as f:
        for r in rows:
            r['tools'] = dict(r['tools'])
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    return rows, outp


def report_sessions(rows, outp):
    by_sid = collections.defaultdict(lambda: collections.Counter())
    by_trig = collections.defaultdict(lambda: collections.Counter())
    for r in rows:
        for key, d in ((r['sid'][:18], by_sid), (r['trig'], by_trig)):
            d[key]['turns'] += 1
            d[key]['req'] += r['req']
            d[key]['cost'] += r['cost']
            d[key][r['validity']] += 1
    print('== 按会话 ==')
    print('%-20s %5s %7s %9s %9s %9s %9s' % ('会话', '回合', '请求', '费用¥', '改文件', '只消息', '只查询'))
    for k, d in sorted(by_sid.items(), key=lambda kv: -kv[1]['cost']):
        print('%-20s %5d %7d %9.2f %9d %9d %9d' % (k, d['turns'], d['req'], d['cost'],
                                                   d['produced'], d['msg_only'], d['read_only']))
    print('\n== 按触发源 ==')
    print('%-10s %5s %7s %9s %9s %9s %9s' % ('触发', '回合', '请求', '费用¥', '改文件', '只消息', '只查询'))
    for k, d in sorted(by_trig.items(), key=lambda kv: -kv[1]['cost']):
        print('%-10s %5d %7d %9.2f %9d %9d %9d' % (k, d['turns'], d['req'], d['cost'],
                                                   d['produced'], d['msg_only'], d['read_only']))
    tot = collections.Counter()
    for r in rows:
        tot['turns'] += 1; tot['req'] += r['req']; tot['cost'] += r['cost']; tot[r['validity']] += 1
    print('%-10s %5d %7d %9.2f %9d %9d %9d' % ('合计', tot['turns'], tot['req'], tot['cost'],
                                               tot['produced'], tot['msg_only'], tot['read_only']))
    print('\n== 最贵的 15 个回合 ==')
    for r in sorted(rows, key=lambda x: -x['cost'])[:15]:
        print('  ¥%5.2f %4d请求 %-14s %-8s %s' % (r['cost'], r['req'], r['sid'][:14], r['trig'],
                                                  r['head'][:70]))
    print('\n明细已落 %s（%d 行）' % (os.path.relpath(outp, ROOT), len(rows)))


def cerebellum_yield(date_str):
    """小脑每次 wake new 的 TSK，前后 30 分钟 registry 有没有该任务的新状态行"""
    log = os.path.join(ROOT, 'reports', 'cerebellum.log')
    reg = os.path.join(ROOT, 'data', 'task-registry.jsonl')
    if not (os.path.exists(log) and os.path.exists(reg)):
        print('缺 cerebellum.log 或 task-registry.jsonl')
        return
    # 每个 task_id 的状态变更时间序列
    hist = collections.defaultdict(list)
    for line in open(reg, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        tid = str(o.get('task_id') or o.get('id') or '')
        ts = str(o.get('ts') or o.get('updated_at') or o.get('created_at') or '')
        if tid and ts:
            hist[tid].append((ts, str(o.get('status') or o.get('state') or '')))
    for tid in hist:
        hist[tid].sort()
    wakes = []
    with open(log, encoding='utf-8', errors='ignore') as f:
        for line in f:
            if date_str not in line and date_str.replace('-', '') not in line:
                continue
            m = re.search(r'(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})[^ ]* wake new: (TSK-[A-Z]+-\d+)', line)
            if m:
                wakes.append((m.group(1), m.group(2)))
    def near(tid, t, window=1800):
        import calendar
        try:
            base = calendar.timegm(datetime.datetime.strptime(t, '%Y-%m-%dT%H:%M:%S').timetuple())
        except Exception:
            return None
        for ts, st in hist.get(tid, []):
            try:
                d = datetime.datetime.fromisoformat(ts.replace('Z', '+00:00'))
                tt = d.replace(tzinfo=None)
                diff = abs(calendar.timegm(tt.timetuple()) - base)
            except Exception:
                continue
            if diff <= window:
                return st
        return None
    hit = 0
    print('\n== 小脑唤醒产出率（%s）==' % date_str)
    for t, tid in wakes:
        st = near(tid, t)
        hit += 1 if st else 0
        print('  %s %-18s 唤醒后30分钟内状态变化：%s' % (t[11:], tid, st or '无'))
    print('  唤醒 %d 次，有状态变化 %d 次 ⇒ 产出率 %.0f%%' % (len(wakes), hit, 100 * hit / max(1, len(wakes))))


def main():
    ap = _UP()
    ap.add_argument('--sessions', action='store_true')
    ap.add_argument('--cerebellum', action='store_true')
    ap.add_argument('--date', default=datetime.date.today().isoformat())
    a = ap.parse_args()
    both = not (a.sessions or a.cerebellum)
    d = datetime.date.fromisoformat(a.date)
    day0 = datetime.datetime.combine(d, datetime.time()).timestamp() * 1000
    if both or a.sessions:
        rows, outp = audit_sessions(day0, a.date)
        report_sessions(rows, outp)
    if both or a.cerebellum:
        cerebellum_yield(a.date)
    return 0


if __name__ == '__main__':
    sys.exit(main())
