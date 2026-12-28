#!/usr/bin/env python3
"""回合预算：把「每回合往返几次」变成可测、可报警的数（2026-11-20 总裁令）。

背景（实测）：今日 532 个回合里，中位 7 次模型往返、P90 22 次、最大 102 次；
只调用 1 次就收工的回合仅占 8%。每次往返都把整段上下文重发一次，往返次数直接等于钱。

用法：
  python3 tools/turn-budget.py now                  # 当前回合已用几次往返（超预算退出码 1）
  python3 tools/turn-budget.py report               # 今日按席位：调用/turn/每turn往返 + 分布
  python3 tools/turn-budget.py report --log         # 追加一行到 reports/turn-budget.jsonl（可看趋势）
  python3 tools/turn-budget.py now --max 3          # 预算内/超预算，供脚本卡口用
"""
import argparse, collections, datetime, glob, json, os, re, subprocess, sys

SESS = os.path.expanduser('~/.dsh-02/sessions')
REPORT = '/home/cx/dptest/reports/turn-budget.jsonl'
BUDGET = 3          # 目标：每回合 ≤3 次往返（今日中位 7，压到 3 即调用量降约六成）


def seat_map():
    m = {}
    try:
        c = json.load(open('/home/cx/dptest/config/agnet/clones.json', encoding='utf-8'))
        for x in c.get('clones') or []:
            sid = (x.get('sid_current') or '').replace('session-', '')[:8]
            if sid:
                m[sid] = x.get('clone_id')
    except Exception:
        pass
    return m


def scan(f, since_ms=0):
    """返回 [(turn_no, calls, tokens)]，按 turn/start 切分。"""
    raw = subprocess.run(['zstdcat', f], capture_output=True).stdout.decode('utf-8', 'ignore')
    turns, cur, tok = [], 0, 0
    for line in raw.splitlines():
        if '"assistant/message"' in line and '"cacheReadTokens"' in line:
            try:
                e = json.loads(line)
            except Exception:
                continue
            if (e.get('time') or 0) < since_ms:
                continue
            u = (e.get('data') or {}).get('usage') or {}
            cur += 1
            tok += (u.get('inputTokens') or 0) + (u.get('cacheReadTokens') or 0) + (u.get('outputTokens') or 0)
        elif '"turn/start"' in line:
            if cur:
                turns.append((len(turns), cur, tok))
            cur, tok = 0, 0
    if cur:
        turns.append((len(turns), cur, tok))
    return turns


def latest_session():
    fs = [p for p in glob.glob(os.path.join(SESS, '*', 'session-*', 'session.v4.jsonl.zstd'))]
    return max(fs, key=os.path.getmtime) if fs else None


def cmd_now(a):
    f = a.session and glob.glob(os.path.join(SESS, '*', 'session-%s*' % a.session, 'session.v4.jsonl.zstd'))
    f = f[0] if f else (latest_session() if not a.session else None)
    if not f:
        print('找不到会话'); return 2
    turns = scan(f)
    sid = f.split('/')[-2].replace('session-', '')[:8]
    if not turns:
        print(f'[{sid}] 无已完成回合'); return 0
    n, calls, tok = turns[-1]
    over = calls > a.max
    print(f'[{sid}] 当前回合往返 {calls} 次（预算 ≤{a.max}）'
          f'{"  ⚠ 超预算" if over else "  ✓"} ｜ 本回合累计 {tok:,} token')
    if a.log:
        with open(REPORT, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps({'kind': 'turn', 'ts': datetime.datetime.now().isoformat(timespec='seconds'),
                                 'sid': sid, 'turn': n, 'calls': calls, 'tokens': tok,
                                 'budget': a.max, 'over': over}, ensure_ascii=False) + '\n')
    return 1 if over else 0


def cmd_report(a):
    since = datetime.datetime.now().replace(hour=0, minute=0, second=0).timestamp() * 1000
    names = seat_map()
    per = collections.defaultdict(lambda: [0, 0])   # calls, turns
    dist = []
    for f in glob.glob(os.path.join(SESS, '*', 'session-*', 'session.v4.jsonl.zstd')):
        if os.path.getmtime(f) * 1000 < since:
            continue
        sid = f.split('/')[-2].replace('session-', '')[:8]
        turns = scan(f, since)
        if not turns:
            continue
        c = sum(t[1] for t in turns); per[names.get(sid, sid)][0] += c; per[names.get(sid, sid)][1] += len(turns)
        dist += [t[1] for t in turns]
    dist.sort()
    print('今日 调用 / 回合 / 每回合往返（目标 ≤%d）：' % BUDGET)
    for seat, (c, t) in sorted(per.items(), key=lambda kv: -kv[1][0])[:10]:
        flag = '⚠' if c / max(1, t) > BUDGET else ' '
        print('  %-2s %-12s %5d 次 / %4d 回合 = %.1f 次' % (flag, seat[:12], c, t, c / max(1, t)))
    if dist:
        n = len(dist)
        print('分布：中位 %.1f ｜ P90 %.1f ｜ 最大 %d ｜ 单次回合占比 %.0f%% ｜ 超预算回合 %.0f%%' % (
            dist[n // 2], dist[int(n * .9)], dist[-1],
            100 * sum(1 for x in dist if x == 1) / n,
            100 * sum(1 for x in dist if x > BUDGET) / n))
        row = {'kind': 'baseline', 'ts': datetime.datetime.now().isoformat(timespec='seconds'), 'turns': n,
               'median': dist[n // 2], 'p90': dist[int(n * .9)], 'max': dist[-1],
               'over_budget_pct': round(100 * sum(1 for x in dist if x > BUDGET) / n, 1),
               'per_seat': {k: {'calls': v[0], 'turns': v[1],
                                'per_turn': round(v[0] / max(1, v[1]), 2)} for k, v in per.items()}}
        if a.log:
            with open(REPORT, 'a', encoding='utf-8') as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + '\n')
            print('已追加 → %s' % REPORT)
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    p1 = sub.add_parser('now'); p1.add_argument('--session'); p1.add_argument('--max', type=int, default=BUDGET)
    p1.add_argument('--log', action='store_true'); p1.set_defaults(fn=cmd_now)
    p2 = sub.add_parser('report'); p2.add_argument('--log', action='store_true'); p2.set_defaults(fn=cmd_report)
    a = ap.parse_args()
    sys.exit(a.fn(a))


if __name__ == '__main__':
    main()
