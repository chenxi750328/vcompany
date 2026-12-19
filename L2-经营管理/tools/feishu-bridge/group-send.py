#!/usr/bin/env python3
"""group-send —— 让任意 DSH 会话（AG）往协作群里发言。
用法: group-send.py "正文" [--chat main|<chat_id>]
"""
import argparse, hashlib, json, pathlib, sys, urllib.request, urllib.error
CREDS = pathlib.Path('/home/cx/.config/feishu-bridge/creds.json')
GROUPS = pathlib.Path('/home/cx/.config/feishu-bridge/groups.json')
# ★ 2026-12-01T15:36（总裁「叫你们接到会议群里咋不来呢」）：
#   creds.json 那个 app **不在会议群** ⇒ 发会议群直接 HTTP 400 Bad Request，而错误里看不出"不是群成员"。
#   兜底：失败后按 apps.json 的 bot 逐个重试（陈小九c = DP/CTO 在会议群成员里）。
APPS_JSON = pathlib.Path('/home/cx/.config/feishu-bridge/apps.json')
FALLBACK_BOTS = ['陈小九c', '陈小九a', '陈小九b']


def _app_token(bot):
    cfg = json.loads(APPS_JSON.read_text(encoding='utf-8'))
    a = next((x for x in cfg.get('apps', []) if (x.get('bot') or x.get('name')) == bot), None)
    if not a:
        return None
    return token(a)


def send_as(cid, text, tok):
    body = {'receive_id': cid, 'msg_type': 'text', 'content': json.dumps({'text': text}, ensure_ascii=False)}
    req = urllib.request.Request('https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id',
        data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Authorization': f"Bearer {tok}"})
    return json.load(urllib.request.urlopen(req, timeout=20))
def token(c):
    r = urllib.request.Request('https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal',
        data=json.dumps({'app_id':c['appId'],'app_secret':c['appSecret']}).encode(),
        headers={'Content-Type':'application/json'})
    return json.load(urllib.request.urlopen(r, timeout=15))['tenant_access_token']
# ★ 2026-12-01T15:57 自伤：正文里带 `--enqueue-from-triage` 这类字样时，argparse 把正文当选项 ⇒ EX_USAGE=64。
#   修：text 变可选；缺省从 stdin 读（`... | group-send.py --chat X`），正文再也不会被当选项解析。
ap = argparse.ArgumentParser(); ap.add_argument('text', nargs='?'); ap.add_argument('--chat', default='main')
ap.add_argument('--selftest', action='store_true', help='自测：加[自测]前缀并 10 秒后自动撤回')
a = ap.parse_args()
if not a.text:
    a.text = sys.stdin.read()
if not a.text.strip():
    print('用法：group-send.py "正文" [--chat main|<chat_id>]  或  echo 正文 | group-send.py --chat X', file=sys.stderr)
    raise SystemExit(64)
g = json.load(open(GROUPS, encoding='utf-8'))
cid = g.get(a.chat, a.chat)
import sys as _s; _s.path.insert(0, '/home/cx/dptest/tools/feishu-bridge')
from group_creds import group_creds
c = group_creds()
text = ('[自测] ' + a.text) if a.selftest else a.text
body = {'receive_id': cid, 'msg_type':'text', 'content': json.dumps({'text': text}, ensure_ascii=False)}
req = urllib.request.Request('https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id',
    data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
    headers={'Content-Type':'application/json','Authorization':f"Bearer {token(c)}"})
try:
    try:
        j = json.load(urllib.request.urlopen(req, timeout=20))
    except urllib.error.HTTPError as _e1:
        # 主 app 不在该群（400）时按 bot 逐个兜底；仍失败则抛出第一个错误
        j = None
        for _b in FALLBACK_BOTS:
            try:
                _t = _app_token(_b)
                if not _t:
                    continue
                _j = send_as(cid, text, _t)
                if _j.get('code') == 0:
                    j = _j
                    print('fallback bot=%s' % _b, file=sys.stderr)
                    break
            except Exception:
                continue
        if j is None:
            raise _e1
    try:
        import os as _os, time as _t, pathlib as _p
        _p.Path('/home/cx/dptest/reports/im-published.jsonl').parent.mkdir(parents=True, exist_ok=True)
        with open('/home/cx/dptest/reports/im-published.jsonl', 'a', encoding='utf-8') as _fh:
            _fh.write(json.dumps({'ts': _t.time(), 'via': 'group-send', 'session': _os.environ.get('DSH_SESSION_ID',''),
                                  'code': j.get('code'), 'message_id': ((j.get('data') or {}).get('message_id')) or '',
                                  'text': text[:120], 'text_hash': hashlib.sha256(text.encode()).hexdigest()[:16]}, ensure_ascii=False) + '\n')
    except Exception:
        pass
    try:
        import hashlib as _h
        _mid = ((j.get('data') or {}).get('message_id')) or ''
        if _mid:
            with open('/home/cx/dptest/reports/sent-messages.jsonl', 'a', encoding='utf-8') as _sf:
                _sf.write(json.dumps({'message_id': _mid,
                                      'sha': _h.sha256(text.encode('utf-8')).hexdigest()[:16],
                                      'chat': cid, 'ts': _t.time()}, ensure_ascii=False) + '\n')
    except Exception:
        pass
    mid = ((j.get('data') or {}).get('message_id')) or ''
    print(f"{'sent' if j.get('code')==0 else 'FAIL'} message_id={mid} code={j.get('code')} {j.get('msg','')}")
    if a.selftest and j.get('code') == 0 and mid:
        import time as _t, urllib.error as _ue
        _t.sleep(10)
        try:
            dreq = urllib.request.Request(f"https://open.feishu.cn/open-apis/im/v1/messages/{mid}", method='DELETE',
                                          headers={'Authorization': f'Bearer {token(c)}'})
            dj = json.loads(urllib.request.urlopen(dreq, timeout=15).read())
            print(f"  [自测] 撤回 code={dj.get('code')} {dj.get('msg','')}")
        except Exception as e:
            print(f"  [自测] 撤回失败 {e}")
    sys.exit(0 if j.get('code')==0 else 1)
except Exception as e:
    print(f"发送异常: {e}"); sys.exit(1)
