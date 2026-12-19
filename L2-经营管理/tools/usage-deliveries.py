#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""窗口内「投递」明细：一条 user/message 就是一次「被扔进某个 AG 会话」。

判据：user/message 记录 + 文本含 TASK 号 ⇒ (该消息, 该 TASK) 一条投递记录。
这是「不管啥形式（session_send / rpc / schedule / 交接）都算」的口径。

输出 /tmp/deliv.jsonl 每行：ts, day, sid, seat, clone, kind, task, head
"""
import argparse, collections, datetime, glob, hashlib, json, os, re, subprocess

TSK = re.compile(r'TSK-[A-Z]+-[0-9]{3,}')


def load_clones():
    m = {}
    try:
        d = json.load(open('/home/cx/dptest/config/agnet/clones.json', encoding='utf-8'))
    except Exception:
        return m
    for c in d.get('clones', []):
        for s in [c.get('sid_current')] + [h.get('sid') for h in (c.get('sid_history') or [])]:
            if s:
                m[s] = (c.get('clone_id'), c.get('seat'))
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
    return t


def day_of(ms):
    try:
        return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%d %H:%M')
    except Exception:
        return ''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--from', dest='frm', required=True)
    ap.add_argument('--to', dest='to', required=True)
    ap.add_argument('--out', default='/tmp/deliv.jsonl')
    a = ap.parse_args()
    clones = load_clones()
    fo = open(a.out, 'w', encoding='utf-8')
    stats = collections.Counter()
    for g in glob.glob('/home/cx/.dsh-02/sessions/**/session*.jsonl.zstd', recursive=True):
        sid = os.path.basename(os.path.dirname(g))
        cid, seat = clones.get(sid, ('?', '?'))
        try:
            raw = subprocess.run(['zstd', '-dc', g], capture_output=True, timeout=900).stdout
        except Exception:
            continue
        for line in raw.splitlines():
            if b'user/message' not in line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if o.get('type') != 'user/message':
                continue
            d = o.get('data') or {}
            ts = ms_of(o)
            day = datetime.datetime.fromtimestamp(ts / 1000, datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%d') if ts else ''
            if day and (day < a.frm or day > a.to):
                continue
            s_ = d.get('source') or {}
            k = s_.get('kind') or '?'
            if k == 'user':
                k = 'user:rpc' if s_.get('rpcId') else 'user:auto'
            txt = text_of(d)
            ids = TSK.findall(txt)
            if not ids:
                continue
            uniq_ids = list(dict.fromkeys(ids))
            for tid in uniq_ids:
                norm = re.sub(r'\s+', ' ', txt.strip())
                fo.write(json.dumps({'ts': ts, 'at': day_of(ts), 'day': day, 'sid': sid, 'seat': seat,
                                     'clone': cid, 'kind': k, 'task': tid,
                                     'h': hashlib.sha1(norm[:300].encode('utf-8')).hexdigest()[:12],
                                     'n': len(norm), 'nid': len(uniq_ids),
                                     'first_id': uniq_ids[0],
                                     'head': norm[:160]}, ensure_ascii=False) + '\n')
                stats[k] += 1
    fo.close()
    print('投递记录写入', a.out, dict(stats))


if __name__ == '__main__':
    main()
