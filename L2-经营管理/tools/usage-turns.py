#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""窗口内逐「轮」明细导出（供 FT 归因 / TOP TASK 诊断用）。

一条轮 = 同 (会话, data.turn)。输出 /tmp/turns-<from>_<to>.jsonl，每行：
  sid, clone, seat, day, turn, req, hit, miss, out, tok,
  first_user_kind, first_user_text(400), kinds(计数),
  tsk(轮内出现过的 TASK 号列表),
  tool_total, tool_uniq, tool_repeat(同 tool+同参 的第2次起计数),
  tool_top([name, count, repeat] 前5),
  err_hits(assistant 文本含 失败/error/timeout/重试 的次数),
  last_text(最后一条 assistant 文本 200 字)

用法：
  python3 tools/usage-turns.py --from 2026-11-22 --to 2026-11-26 --out /tmp/turns.jsonl
"""
import argparse, collections, datetime, glob, hashlib, json, os, re, subprocess, sys

TSK = re.compile(r'TSK-[A-Z]+-[0-9]{3,}')
ERR = re.compile(r'(失败|报错|超时|timeout|Error|error|重试|重跑|不通过|rc=[1-9])')


def load_clones():
    p = '/home/cx/dptest/config/agnet/clones.json'
    m = {}
    try:
        d = json.load(open(p, encoding='utf-8'))
    except Exception:
        return m
    for c in d.get('clones', []):
        sids = [c.get('sid_current')] + [h.get('sid') for h in (c.get('sid_history') or [])]
        for s in sids:
            if s:
                m[s] = (c.get('clone_id'), c.get('seat'), c.get('dsh_title'))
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
                if it.get('type') in ('text', 'reasoning', 'output_text') and isinstance(it.get('text'), str):
                    out.append(it['text'])
                elif isinstance(it.get('text'), str):
                    out.append(it['text'])
                elif isinstance(it.get('content'), (str, list)):
                    out.append(blocks_text(it['content']))
    return '\n'.join(x for x in out if x)


def text_of(payload):
    """data 里抠纯文本：兼容 message.content 块数组 / 直接 text 字段。"""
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


def day_of(ms):
    try:
        return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime('%Y-%m-%d')
    except Exception:
        return ''


def ms_of(o):
    t = o.get('time') or 0
    if isinstance(t, str):
        try:
            return datetime.datetime.fromisoformat(t.replace('Z', '+00:00')).timestamp() * 1000
        except Exception:
            return 0
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='frm', required=True)
    ap.add_argument('--to', dest='to', required=True)
    ap.add_argument('--out', default='/tmp/turns.jsonl')
    a = ap.parse_args()
    clones = load_clones()
    fo = open(a.out, 'w', encoding='utf-8')
    stats = collections.Counter()

    for g in glob.glob('/home/cx/.dsh-02/sessions/**/session*.jsonl.zstd', recursive=True):
        sid = os.path.basename(os.path.dirname(g))
        cid, seat, title = clones.get(sid, ('?', '?', '?'))
        try:
            raw = subprocess.run(['zstd', '-dc', g], capture_output=True, timeout=900).stdout
        except Exception:
            continue
        recs = {}          # turn -> record
        cur = [None]       # 当前轮（由 assistant/tool 记录推进）
        pending = []       # 尚未挂到任何轮的 user 消息（场首）

        def new_rec(tn, day):
            r = {'turn': tn, 'day': day, 'req': 0, 'hit': 0, 'miss': 0, 'out': 0,
                 'first_kind': '', 'first_text': '', 'kinds': collections.Counter(),
                 'tsk': set(), 'tsk_n': collections.Counter(), 'tools': collections.Counter(), 'errs': 0, 'last': '',
                 'inwin': False, 'backends': collections.Counter(), 'tools_by_name': collections.Counter()}
            if pending:
                for k, txt in pending:
                    r['kinds'][k] += 1
                    if not r['first_kind']:
                        r['first_kind'], r['first_text'] = k, txt
                    for x in TSK.findall(txt):
                        r['tsk'].add(x); r['tsk_n'][x] += 1
                pending.clear()
            return r

        for line in raw.splitlines():
            if b'/message' not in line and b'/call' not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            t, d = o.get('type'), (o.get('data') or {})
            if t == 'user/message':
                s_ = d.get('source') or {}
                k = s_.get('kind') or '?'
                if k == 'user':
                    k = 'user:rpc' if s_.get('rpcId') else 'user:auto'
                txt = text_of(d)
                tn = cur[0]
                if tn is not None and tn in recs:      # 轮内 steer
                    r = recs[tn]
                    r['kinds'][k] += 1
                    if not r['first_kind']:
                        r['first_kind'], r['first_text'] = k, txt
                    for x in TSK.findall(txt):
                        r['tsk'].add(x); r['tsk_n'][x] += 1
                else:
                    pending.append((k, txt))
                continue
            tn = d.get('turn')
            if tn is None:
                continue
            day = day_of(ms_of(o))
            if t == 'tool/call':
                cur[0] = tn
                r = recs.get(tn) or recs.setdefault(tn, new_rec(tn, day))
                nm = d.get('name') or '?'
                key = nm + '|' + hashlib.sha1(
                    (d.get('arguments') or '').encode('utf-8', 'replace')).hexdigest()[:10]
                r['tools'][key] += 1
                r.setdefault('tools_by_name', collections.Counter())[nm] += 1
                continue
            if t != 'assistant/message':
                continue
            cur[0] = tn
            r = recs.get(tn) or recs.setdefault(tn, new_rec(tn, day))
            if not (a.frm <= day <= a.to):
                continue
            r['inwin'] = True
            if not r['day'] or day < r['day']:
                r['day'] = day
            ms = (d.get('message') or {}).get('source') or {}
            if ms.get('kind'):
                r.setdefault('backends', collections.Counter())[str(ms.get('kind'))] += 1
            u = d.get('usage') or {}
            r['req'] += 1
            r['hit'] += int(u.get('cacheReadTokens') or 0)
            r['miss'] += int(u.get('inputTokens') or 0)
            r['out'] += int(u.get('outputTokens') or 0)
            txt = text_of(d)
            for x in TSK.findall(txt):
                r['tsk'].add(x); r['tsk_n'][x] += 1
            if ERR.search(txt):
                r['errs'] += 1
            if txt.strip():
                r['last'] = txt

        for tn, st in recs.items():
            if not st['inwin']:
                continue
            tools = st['tools']
            tot = sum(tools.values())
            rep = sum(v - 1 for v in tools.values())
            top = [[k.split('|')[0], v, v - 1] for k, v in tools.most_common(5)]
            rec = {'sid': sid, 'clone': cid, 'seat': seat, 'day': st['day'], 'turn': tn,
                   'req': st['req'], 'hit': st['hit'], 'miss': st['miss'], 'out': st['out'],
                   'tok': st['hit'] + st['miss'] + st['out'],
                   'first_user_kind': st['first_kind'], 'first_user_text': st['first_text'][:400],
                   'kinds': dict(st['kinds']), 'tsk': sorted(st['tsk']),
                   'tsk_n': dict(st['tsk_n']),
                   'tool_total': tot, 'tool_uniq': len(tools), 'tool_repeat': rep, 'tool_top': top,
                   'err_hits': st['errs'], 'last_text': st['last'][:400],
                   'backend': (st['backends'].most_common(1)[0][0] if st['backends'] else ''),
                   'tools_by_name': dict(st['tools_by_name'])}
            fo.write(json.dumps(rec, ensure_ascii=False) + '\n')
            stats['turns'] += 1
            stats['tok'] += rec['tok']
            stats['tools'] += tot
            stats['repeat'] += rep
            if rec['tsk']:
                stats['turns_with_task'] += 1

    fo.close()
    print(json.dumps({'out': a.out, 'turns': stats['turns'], 'tokens_B': round(stats['tok'] / 1e9, 3),
                      'turns_with_task': stats['turns_with_task'], 'tool_calls': stats['tools'],
                      'tool_repeat': stats['repeat'],
                      'repeat_pct': round(stats['repeat'] / stats['tools'] * 100, 1) if stats['tools'] else 0},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
