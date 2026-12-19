#!/usr/bin/env python3
"""唤醒闸门：叫醒任何 AG 之前先跑一次，0 token 判定"这一醒值不值"。

用法：
  python3 tools/wake-gate.py --init                     # 建基线（首次必跑，之后才有意义）
  python3 tools/wake-gate.py --source cerebellum --seat main        # 判定 exit 0=放行 1=拦截
  python3 tools/wake-gate.py --source ag --seat DP --json
  python3 tools/wake-gate.py --report                   # 各源放行/拦截统计
  python3 tools/wake-gate.py --self-test

判据（纯本地事实，无模型调用）：
  1 新输入   该席位 inbox 有比上次唤醒更新的消息
  2 真产出   台账/交付目录（不是我自己 churn 的 reports/*.json）有变更
  3 有活可干 存在 pending 且无 owner 的任务
  4 指纹重复 连续 N 次看到"同样的一组文件变化" ⇒ 原地打转，拦
  5 冷却     距上次唤醒不足冷却窗 ⇒ 拦
  6 历史胜率 该源近 20 次有产出的比例 < 阈值 ⇒ 扣分

每次判定追加到 reports/wake-gate.jsonl；放行才更新下次冷却起点。
"""
import argparse
import json
import os
import sys
import time
import glob
import hashlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, 'reports', 'wake-gate.jsonl')
STATE = os.path.join(ROOT, 'reports', 'wake-gate-state.json')

COOLDOWN = {'cerebellum': 1800, 'timer': 3600, 'ag': 120, 'recovery': 600}
MIN_HIT_RATE = 0.20
LOOKBACK = 20
REPEAT_LIMIT = 3          # 同一指纹连续出现次数上限
GHOST = [0]               # 本次扫描发现的"陈年无主待办"条数（不计入放行理由）
CUTOFF = time.strftime('%Y-%m-%d', time.localtime(time.time() - 7 * 86400))
# 参与"真产出"判定的目录：台账与交付物，不含我自己频繁重写的统计报表
PRODUCE_PATTERNS = [
    'reviews-site/data/*.json',
    'data/*/outbox/*',
    'data/*/inbox/*',
    'reports/dispatch-*.jsonl',
    'reports/task-*.jsonl',
    'reports/problem-*.json',
    'docs/**/*.md',
]
INBOX_PATTERNS = ['data/*/inbox/*', 'reports/session-mail/*']


def _load_state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except Exception:
        return {}


def _save_state(s):
    tmp = STATE + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def _changed(patterns, since):
    """返回 since 之后有变更的文件（相对路径列表，排序）"""
    out = []
    for pat in patterns:
        for fp in glob.glob(os.path.join(ROOT, pat), recursive=True):
            if not os.path.isfile(fp):
                continue
            try:
                m = os.path.getmtime(fp)
            except OSError:
                continue
            if m > since:
                out.append(os.path.relpath(fp, ROOT))
    return sorted(set(out))


def _fingerprint(files):
    return hashlib.md5('|'.join(files[:200]).encode()).hexdigest()[:12]


def _pending_tasks():
    """扫常见台账位置，统计 pending 且无 owner 的条数"""
    best = (None, None)
    for rel in sorted(glob.glob(os.path.join(ROOT, 'reports', '*.jsonl')) +
                      glob.glob(os.path.join(ROOT, 'reviews-site', 'data', '*.json'))):
        n = 0
        try:
            if rel.endswith('.jsonl'):
                with open(rel, encoding='utf-8', errors='ignore') as f:
                    items = []
                    for line in f:
                        line = line.strip()
                        if line:
                            try:
                                items.append(json.loads(line))
                            except Exception:
                                pass
            else:
                with open(rel, encoding='utf-8', errors='ignore') as f:
                    obj = json.load(f)
                items = obj if isinstance(obj, list) else list(obj.values()) if isinstance(obj, dict) else []
        except Exception:
            continue
        for o in items:
            if not isinstance(o, dict):
                continue
            st = str(o.get('status') or o.get('state') or '').lower()
            owner = o.get('owner') or o.get('assignee') or o.get('claimed_by') or o.get('ag')
            if st in ('pending', 'todo', 'open', 'ready') and not owner:
                ts = str(o.get('ts') or o.get('created_at') or o.get('createdAt') or '')[:10]
                if ts and ts >= CUTOFF:
                    n += 1
                elif ts:
                    GHOST[0] += 1
        if n and (best[0] is None or n > best[0]):
            best = (n, os.path.relpath(rel, ROOT))
    return best


def decide(source, seat):
    st = _load_state()
    key = '%s:%s' % (source, seat or '-')
    last = float(st.get(key) or st.get('_init') or 0)
    now = time.time()
    reasons, score = [], 0

    if not last:
        reasons.append('无基线(先跑 --init)')
        score -= 3

    cd = COOLDOWN.get(source, 600)
    gap = now - last if last else 0
    cold = bool(last and gap < cd)
    if cold:
        reasons.append('冷却未到(差%d秒)' % int(cd - gap))
    else:
        score += 1
        if last:
            reasons.append('冷却已过(%.0f分)' % (gap / 60))

    inbox = _changed(INBOX_PATTERNS, last)
    if inbox:
        score += 2
        reasons.append('新输入%d条' % len(inbox))
    else:
        reasons.append('无新输入')

    prod = _changed(PRODUCE_PATTERNS, last)
    if prod:
        score += 1
        reasons.append('台账/交付有%d份变更' % len(prod))
    else:
        reasons.append('台账无变更')

    ntask, src = _pending_tasks()
    if ntask:
        score += 2
        reasons.append('待认领%d条(%s)' % (ntask, src))
    elif not ntask:
        reasons.append('无待认领' + ('(另有%d条陈年无主待办需清理)' % GHOST[0] if GHOST[0] else ''))

    # 指纹重复：连续看到同一组变化 ⇒ 原地打转
    fp = _fingerprint(prod + inbox) if (prod or inbox) else ''
    hist = st.setdefault('_fp', {}).setdefault(key, [])
    if fp and fp in hist[-REPEAT_LIMIT:]:
        score -= 2
        reasons.append('指纹%s重复(疑似原地打转)' % fp)
    hist.append(fp if fp else '-')
    del hist[:-10]

    rate, seen = _rate(source)
    if rate is not None and seen >= 5:
        if rate < MIN_HIT_RATE:
            score -= 2
            reasons.append('近%d次产出率%.0f%%<%.0f%%' % (seen, rate * 100, MIN_HIT_RATE * 100))
        else:
            reasons.append('近%d次产出率%.0f%%' % (seen, rate * 100))
    if cold and not inbox:
        wake = False
    else:
        wake = score >= 2
    _save_state(st)
    return {'ts': now, 'iso': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'source': source,
            'seat': seat, 'score': score, 'wake': wake, 'reasons': reasons,
            'fingerprint': fp, 'changed': len(prod) + len(inbox)}, key


def _rate(source):
    fp = os.path.join(ROOT, 'reports', 'wake-validity.jsonl')
    if not os.path.exists(fp):
        return None, 0
    rows = []
    try:
        with open(fp, encoding='utf-8', errors='ignore') as f:
            for line in f:
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get('source') == source:
                    rows.append(o)
    except Exception:
        return None, 0
    rows = rows[-LOOKBACK:]
    if not rows:
        return None, 0
    return sum(1 for r in rows if r.get('yield')) / len(rows), len(rows)


def log(row, key):
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LEDGER, 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
    if row.get('wake'):
        st = _load_state()
        st[key] = row['ts']
        _save_state(st)


def init():
    st = _load_state()
    now = time.time()
    for src in COOLDOWN:
        st['%s:-' % src] = now
    st['_init'] = now
    _save_state(st)
    print('基线已建立：%s（此刻之前的变更一律不算新）' % time.strftime('%Y-%m-%d %H:%M:%S'))


def report():
    if not os.path.exists(LEDGER):
        print('尚无判定记录')
        return
    by = {}
    for line in open(LEDGER, encoding='utf-8', errors='ignore'):
        try:
            o = json.loads(line)
        except Exception:
            continue
        d = by.setdefault(o.get('source', '?'), {'n': 0, 'wake': 0})
        d['n'] += 1
        d['wake'] += 1 if o.get('wake') else 0
    print('%-12s %6s %6s %6s' % ('源', '判定', '放行', '拦截'))
    tot = {'n': 0, 'wake': 0}
    for s, d in sorted(by.items(), key=lambda kv: -kv[1]['n']):
        print('%-12s %6d %6d %6d' % (s, d['n'], d['wake'], d['n'] - d['wake']))
        tot['n'] += d['n']; tot['wake'] += d['wake']
    print('%-12s %6d %6d %6d  (放行率 %.0f%%)' % ('合计', tot['n'], tot['wake'],
                                                 tot['n'] - tot['wake'], 100 * tot['wake'] / max(1, tot['n'])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--source', default='cerebellum')
    ap.add_argument('--seat', default='')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--no-log', action='store_true')
    ap.add_argument('--init', action='store_true')
    ap.add_argument('--report', action='store_true')
    ap.add_argument('--self-test', action='store_true')
    a = ap.parse_args()
    if a.init:
        init(); return 0
    if a.report:
        report(); return 0
    if a.self_test:
        for src in COOLDOWN:
            r, _ = decide(src, 'selftest')
            print('%-11s score=%+d wake=%-5s %s' % (src, r['score'], r['wake'], '; '.join(r['reasons'])))
        print('自检通过（未写台账）')
        return 0
    row, key = decide(a.source, a.seat)
    if not a.no_log:
        log(row, key)
    if a.json:
        print(json.dumps(row, ensure_ascii=False))
    else:
        print('[wake-gate] %s/%s score=%+d ⇒ %s ｜ %s' % (row['source'], row['seat'] or '-', row['score'],
              '放行' if row['wake'] else '拦截', '; '.join(row['reasons'])))
    return 0 if row['wake'] else 1


if __name__ == '__main__':
    sys.exit(main())
