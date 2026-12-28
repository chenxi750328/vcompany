#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ag-rules-in-prompt.py —— 从**各 AG 自己的会话日志**里掏出它真收到的规则段。

为什么能这么干（2026-11-24 实证）：DSH 会话日志会把当轮注入的 instructions 落进 transcript，
我的会话里 '注册表已批准规则' 出现 34 次。所以「AG 到底读没读到某条规则」不需要重启、不需要问、
不需要复算 —— 打开它的会话日志，取**最后一次**出现的那段，就是它的 prompt 现状。

用法：
  python3 tools/ag-rules-in-prompt.py                 # 全部登记 AG，出表 + 落 reports/l1l2-inject-real/
  python3 tools/ag-rules-in-prompt.py --ag chenzhengqi --full
退出码 0=至少一个 AG 有实证 / 1=一个都没有
"""
import argparse, json, os, re, subprocess, sys

BASE = '/home/cx/dptest'
SESS_ROOT = '/home/cx/.dsh-02/sessions/--home-cx-dptest--'
OUT_DIR = f'{BASE}/reports/l1l2-inject-real'
MARK = '注册表已批准规则'
RULE_RE = re.compile(r'(?:^|[\\s"（])- (R-(?:LEGACY-\d{3}|\d{3,8})|GOV-[A-Z-]+)(?:〔|：)')


def decompress(path):
    p = subprocess.run(['zstd', '-dc', path], capture_output=True)
    return p.stdout.decode('utf-8', 'replace')


def last_rules_event(text):
    """取最后一次出现规则段的那个事件（整行 JSON），返回 (event_dict, 片段文本)"""
    best = None
    for line in text.splitlines():
        if MARK not in line:
            continue
        best = line
    if not best:
        return None
    try:
        ev = json.loads(best)
    except Exception:
        ev = None
    return ev, best


def extract_block(snippet):
    """从事件 JSON 文本里抠出规则段正文（到『正文不在 prompt 里』或区块结束）"""
    s = snippet
    i = s.find(MARK)
    if i < 0:
        return ''
    seg = s[i:i + 6000]
    j = seg.find('REGISTRY-AUTO:END')
    if j > 0:
        seg = seg[:j]
    # JSON 里的转义还原
    seg = seg.encode('utf-8').decode('unicode_escape', 'ignore') if '\\u' in seg else seg
    return seg.replace('\\n', '\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ag', default='')
    ap.add_argument('--full', action='store_true')
    a = ap.parse_args()

    clones = json.load(open(f'{BASE}/config/agnet/clones.json', encoding='utf-8')).get('clones') or []
    targets = []
    seen = set()
    for c in clones:
        sid = c.get('sid_current')
        seat = c.get('seat')
        if not sid or sid in seen:
            continue
        if a.ag and a.ag != seat:
            continue
        seen.add(sid)
        targets.append({'seat': seat, 'clone': c.get('clone_id'), 'sid': sid})

    os.makedirs(OUT_DIR, exist_ok=True)
    rows = []
    for t in targets:
        path = os.path.join(SESS_ROOT, f"session-{t['sid'].replace('session-', '')}", 'session.v4.jsonl.zstd')
        if not os.path.exists(path):
            rows.append({**t, 'state': 'no_session_file'})
            continue
        text = decompress(path)
        got = last_rules_event(text)
        if not got:
            rows.append({**t, 'state': 'prompt_not_in_log'})
            continue
        ev, snippet = got
        block = extract_block(snippet)
        ids = sorted(set(RULE_RE.findall(block)))
        ts = None
        if ev:
            ts = ev.get('time') or ev.get('data', {}).get('time')
        rows.append({**t, 'state': 'found', 'ids': ids, 'id_count': len(ids),
                     'block_chars': len(block), 'at': ts,
                     'file': os.path.join(OUT_DIR, f"{t['seat']}.{t['clone']}.txt")})
        with open(rows[-1]['file'], 'w', encoding='utf-8') as f:
            f.write(f"# {t['seat']} / {t['clone']} / {t['sid']}\n# 来源：会话日志最后一次注入事件（真数据，非复算）\n\n{block}\n")

    json.dump({'generated_at': __import__('datetime').datetime.now().astimezone().isoformat(timespec='seconds'),
               'rows': rows}, open(f'{BASE}/reports/ag-rules-in-prompt.json', 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)

    ok = [r for r in rows if r['state'] == 'found']
    print(f"{'席位':<12}{'分身':<10}{'状态':<18}{'规则条数':>6}{'段字数':>7}")
    for r in rows:
        if a.ag and r['seat'] != a.ag:
            continue
        if r['state'] == 'found':
            print(f"{r['seat']:<12}{str(r['clone']):<10}{'实证' :<18}{r['id_count']:>6}{r['block_chars']:>7}  {','.join(r['ids'][:4])}…")
        else:
            print(f"{r['seat']:<12}{str(r['clone']):<10}{r['state']:<18}{'-':>6}{'-':>7}")
    print(f"\n实证 {len(ok)}/{len(rows)} 个会话；落盘 {OUT_DIR}/（每 AG 一份真文本）")
    if a.full:
        for r in ok:
            if a.ag and r['seat'] != a.ag:
                continue
            print('=' * 70); print(open(r['file'], encoding='utf-8').read())
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
