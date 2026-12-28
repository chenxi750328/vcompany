#!/usr/bin/env python3
"""token-attrib.py —— 按会话/席位归因真实模型调用（成本归因的唯一可信口径）

口径（2026-11-20 陈小九，AP ④ 要求）：
  成本只能 = 真实模型调用次数 × 单次上下文
  调用次数必须来自 message.usage（会话日志里唯一带 cacheReadTokens 的字段），
  不能用会话事件数推断 —— 实测 767 次 inbox-merge 注入 0 次模型调用。

【口径说明 · 2026-11-20 定稿（前后错过两次，都记在这里）】
  错① 我一度说"本口径约 1.9~2.0 倍于官方，是账户范围差异（t2 走另一个 key），官方低估 48%"——**错**。
      三个 deepseek provider 的 apiKeyEnv 都是 DEEPSEEK_API_KEY（同一账户）。
  错② 真因是**本工具用本机时区(CST)切日**，而官方账单与 usage-report.py 用 **UTC 切日**：
      窗口整体平移 8 小时，把「昨天 UTC 后半天」算进今天 ⇒ 总量虚高约 2 倍。
  证据（可复算，2026-11-20）：
      reports/usage/usage-11-20.json → tokens.days['11-20'].models['deepseek-official/deepseek-flash']
        = 183,360,357
      本工具 --date 2026-11-20 --until 06:43（UTC 00:00–06:43）
        deepseek-official/deepseek-flash = 183,360,357   ← **逐字节相同**
      同文件 billing(deepseek_official) 463.4M vs dsh 视图 458.2M ⇒ 差 1%，同一账户两个视图。
  ⇒ 现在本工具与 reports/usage/usage-<日期>.json 的 dsh 视图同口径，可直接对话。
  ⚠️ 比较必须锁窗口：同一个日期在不同时刻跑，总量必然不同（会话还在长）。
     例：2026-11-20 UTC 全天，15:12 跑是 479M，15:25 跑是 501M —— 不是"涨了"，是窗口右端在走。
     要比就固定 `--date + --until`，或者都取满日之后（次日再比）。
用法：
  python3 tools/token-attrib.py                 # 今天
  python3 tools/token-attrib.py --date 2026-11-19
  python3 tools/token-attrib.py --sid fe5eeb94  # 单会话逐小时
"""
import json, glob, os, sys, subprocess, datetime, collections, argparse

SESS = '/home/cx/.dsh-02/sessions/*/*/session.v4.jsonl.zstd'
ROSTER = '/home/cx/dptest/config/dispatch/roster.json'


def seat_map():
    m = {}
    # clones.json 是会话↔分身的唯一绑定点（identity-gate 同一真源），优先用它
    try:
        c = json.load(open('/home/cx/dptest/config/agnet/clones.json', encoding='utf-8'))
        for x in c.get('clones') or []:
            sid = (x.get('sid_current') or '').replace('session-', '')[:8]
            if sid:
                m[sid] = x.get('clone_id') or sid
    except Exception:
        pass
    try:
        r = json.load(open(ROSTER, encoding='utf-8'))
        for a in r.get('ags') or []:
            sid = (a.get('session_id') or '').replace('session-', '')[:8]
            if sid:
                m.setdefault(sid, a.get('name') or a.get('ag_id') or sid)
    except Exception:
        pass
    return m


def scan(p, day_start, day_end, sid_filter=None):
    sid = os.path.basename(os.path.dirname(p)).replace('session-', '')[:8]
    if sid_filter and sid != sid_filter:
        return None
    try:
        raw = subprocess.run(['zstd', '-dc', p], capture_output=True, timeout=180).stdout.decode('utf-8', 'replace')
    except Exception:
        return None
    calls = 0; tin = tcr = tout = 0; hours = collections.Counter()
    by_route = collections.Counter(); route_tok = collections.Counter()
    for line in raw.splitlines():
        if '"assistant/message"' not in line or '"cacheReadTokens"' not in line:
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        t = e.get('time') or 0
        if not t or not (day_start <= t < day_end):
            continue
        d = e.get('data') or {}
        u = d.get('usage') or {}
        if not isinstance(u, dict) or 'cacheReadTokens' not in u:
            continue
        calls += 1
        src = (d.get('message') or {}).get('source') or {}
        route = '%s/%s' % (src.get('provider') or '?', src.get('model') or '?') if isinstance(src, dict) else '?'
        by_route[route] += 1
        route_tok[route] += (u.get('inputTokens') or 0) + (u.get('cacheReadTokens') or 0) + (u.get('outputTokens') or 0)
        tin += u.get('inputTokens') or 0
        tcr += u.get('cacheReadTokens') or 0
        tout += u.get('outputTokens') or 0
        hours[datetime.datetime.fromtimestamp(t / 1000).strftime('%H')] += u.get('cacheReadTokens') or 0
    if not calls:
        return None
    return {'sid': sid, 'calls': calls, 'in': tin, 'cache': tcr, 'out': tout,
            'total': tin + tcr + tout, 'hours': hours,
            'by_route': by_route, 'route_tok': route_tok}


def _cst_span(day, until):
    """把 UTC 窗口换算成本机(CST=UTC+8)的可读区间，并算准跨日。"""
    import datetime as _dt
    hi = until or '24:00'
    hh, mm = (int(x) for x in hi.split(':'))
    end = _dt.datetime.strptime(day + ' 00:00', '%Y-%m-%d %H:%M') + _dt.timedelta(hours=hh + 8, minutes=mm)
    start = _dt.datetime.strptime(day + ' 08:00', '%Y-%m-%d %H:%M')
    tail = '' if hi != '24:00' else ' (次日)'
    return f"{start:%Y-%m-%d %H:%M} – {end:%Y-%m-%d %H:%M}{tail if False else ''}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--date')
    ap.add_argument('--sid')
    ap.add_argument('--by-seat-route', action='store_true',
                    help='按 席位×路由 汇总（回答"哪个席位在花钱"；回答不了"哪件事在花钱"）')
    ap.add_argument('--until', default='', help='截止时间 HH:MM（UTC 日窗口内），对齐官方快照生成时刻')
    a = ap.parse_args()
    day = a.date or datetime.date.today().strftime('%Y-%m-%d')
    # 2026-11-20 定位（AP 销账后我又自查）：**日切必须用 UTC**。
    # 官方 DeepSeek 账单的 day 键、以及 tools/usage-report.py 都是 UTC 切日；
    # 本工具原先用本机时区(CST=UTC+8)切日 ⇒ 窗口整体平移 8 小时，
    # 把「昨天 UTC 后半天」算进「今天」，于是总量虚高约 2 倍（实测 793M vs 官方 394.8M）。
    # 改成 UTC 后：UTC 00:00–06:43 得 2,563 次 / 423.8M，官方快照 2,296 次 / 394.8M（差 ~7%，快照延迟）。
    d0 = datetime.datetime.strptime(day + ' 00:00', '%Y-%m-%d %H:%M').replace(tzinfo=datetime.timezone.utc)
    day_start = d0.timestamp() * 1000
    day_end = (d0 + datetime.timedelta(days=1)).timestamp() * 1000
    a.until = getattr(a, 'until', None)
    names = seat_map()
    rows = []
    for p in glob.glob(SESS):
        if os.path.getmtime(p) * 1000 < day_start:
            continue
        hi = day_end
        if a.until:
            hh, mm = a.until.split(':')
            hi = day_start + (int(hh) * 60 + int(mm)) * 60000
        r = scan(p, day_start, min(hi, day_end), a.sid)
        if r:
            r['seat'] = names.get(r['sid'], r['sid'])
            rows.append(r)
    rows.sort(key=lambda r: -r['total'])
    if a.by_seat_route:
        agg = collections.defaultdict(lambda: [0, 0])
        for r in rows:
            for rt, n in r['by_route'].items():
                agg[(r['seat'], rt)][0] += n
                agg[(r['seat'], rt)][1] += r['route_tok'][rt]
        print('席位 × 路由（按 token 降序）')
        print('%-16s%-34s%7s%16s' % ('席位', '路由', '调用', 'token'))
        for (seat, rt), (n, tok) in sorted(agg.items(), key=lambda kv: -kv[1][1])[:25]:
            print('%-16s%-34s%7d%16s' % (seat[:15], rt, n, format(tok, ',')))
        print()
        print('⚠️ 本视图只回答「哪个席位在花钱」，回答不了「哪件事在花钱」——')
        print('   message 上没有 task_id 标签；一个会话里混着巡检、派单、自己的活。')
        return

    if a.sid:
        for r in rows:
            print(f"{r['seat']} ({r['sid']}) {r['calls']} 次调用")
            for rt, n in r['by_route'].most_common():
                print(f'  路由 {rt}: {n} 次 / {r["route_tok"][rt]:,} token')
            for h, cr in sorted(r['hours'].items()):
                print(f'  {h}:00  上下文读取 {cr:,}')
        return
    print(f'{"席位":16}{"会话":10}{"调用":>7}{"输入":>10}{"上下文读取":>14}{"输出":>9}{"合计":>14}')
    for r in rows:
        print(f"{r['seat'][:15]:16}{r['sid']:10}{r['calls']:>7}{r['in']:>10,}{r['cache']:>14,}{r['out']:>9,}{r['total']:>14,}")
    tc = sum(r['calls'] for r in rows); tt = sum(r['total'] for r in rows)
    print('\n按路由（provider/model）—— 这条才是"谁在花钱"：')
    all_rt = collections.Counter(); all_tok = collections.Counter()
    for r in rows:
        for rt, n in r['by_route'].items():
            all_rt[rt] += n; all_tok[rt] += r['route_tok'][rt]
    for rt, n in all_rt.most_common():
        print(f"  {rt:32}{n:>7} 次 {all_tok[rt]:>14,} token")
    print(f"\n合计：{len(rows)} 个有调用的会话 / {tc:,} 次真实模型调用 / {tt:,} token"
          f"（窗口 {day} 00:00–{a.until or '24:00'} **UTC**"
          f"{'；仅到 ' + a.until + ' UTC（对齐官方快照），**不是全天**' if a.until else ''}"
          f"；= 本机 {_cst_span(day, a.until)} CST）")
    print('⚠️ 日切口径：UTC（与官方账单 / usage-report.py 一致）。曾用本机时区切日导致虚高约 2 倍，2026-11-20 已改。')
    print('⚠️ 绝对金额以 reports/usage/usage-<日期>.json 为准；本工具口径与该文件同窗口时吻合到 ~7% 以内（快照延迟）。')
    print('口径：只数 message.usage 带 cacheReadTokens 的记录；不等于会话事件数，也绝不乘注入次数。')


if __name__ == '__main__':
    main()
