#!/usr/bin/env python3
"""send-disposition-card.py —— 给某个 CCB 议题发"处置卡"（写意见→退回重评 / 签字 / 驳回）

用法: send-disposition-card.py CCB-20261007-4 ["标题"] ["正文补充"]
模板: cards/ccb-disposition.json（飞书卡片 1.0；form 与按钮必须带 name，实测踩过 3 次坑）
"""
import json, pathlib, sys, urllib.request, urllib.error

HERE = pathlib.Path(__file__).parent
CREDS = pathlib.Path('/home/cx/.config/feishu-bridge/creds.json')


def token(c):
    r = urllib.request.Request('https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal',
        data=json.dumps({'app_id': c['appId'], 'app_secret': c['appSecret']}).encode(),
        headers={'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(r, timeout=15))['tenant_access_token']


def main() -> int:
    item = sys.argv[1] if len(sys.argv) > 1 else ''
    if not item:
        print(__doc__); return 2
    tpl = json.loads((HERE / 'cards' / 'ccb-disposition.json').read_text(encoding='utf-8'))
    # 把模板里的 item 占位替换成目标议题
    raw = json.dumps(tpl, ensure_ascii=False).replace('CCB-20261007-4', item)
    card = json.loads(raw)
    if len(sys.argv) > 2:
        card['header']['title']['content'] = sys.argv[2]
    if len(sys.argv) > 3:
        card['elements'].insert(0, {"tag": "div", "text": {"tag": "lark_md", "content": sys.argv[3]}})
    cred = json.loads(CREDS.read_text(encoding='utf-8'))
    body = {"receive_id": cred['defaultOpenId'], "msg_type": "interactive", "content": json.dumps(card, ensure_ascii=False)}
    req = urllib.request.Request('https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=open_id',
        data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Authorization': f"Bearer {token(cred)}"})
    try:
        j = json.load(urllib.request.urlopen(req, timeout=20))
        print(f"{'sent' if j.get('code')==0 else 'FAIL'} id={(j.get('data') or {}).get('message_id')} code={j.get('code')}")
        return 0 if j.get('code') == 0 else 1
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code}: {e.read().decode('utf-8','replace')[:200]}"); return 1


if __name__ == '__main__':
    raise SystemExit(main())
