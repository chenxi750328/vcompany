#!/usr/bin/env python3
"""add-bots-to-group.py —— 把 apps.json 里配好的机器人拉进协作群（各自用自身凭据）

用法: add-bots-to-group.py [--dry]
每个机器人：tenant_access_token → POST /im/v1/chats/{chat_id}/members (member_id_type=app_id)
"""
import json, pathlib, sys, urllib.request, urllib.error
APPS = pathlib.Path('/home/cx/.config/feishu-bridge/apps.json')

def token(a):
    r = urllib.request.Request('https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal',
        data=json.dumps({'app_id': a['appId'], 'app_secret': a['appSecret']}).encode(),
        headers={'Content-Type': 'application/json'})
    return json.loads(urllib.request.urlopen(r, timeout=15).read())['tenant_access_token']

def main() -> int:
    cfg = json.loads(APPS.read_text(encoding='utf-8'))
    chat = cfg.get('sharedChatId', '')
    dry = '--dry' in sys.argv
    if not chat:
        print('  apps.json 缺 sharedChatId'); return 2
    usable = [a for a in cfg.get('apps', []) if a.get('appId') and a.get('appSecret')]
    if not usable:
        print('  没有已配置凭据的机器人（先在 apps.json 填 appId/appSecret）'); return 0
    for a in usable:
        if dry:
            print(f"  [dry] 将把 {a['bot']}（app_id={a['appId'][:12]}…）拉进群 {chat[:16]}…"); continue
        try:
            t = token(a)
            body = {'member_id_type': 'app_id', 'member_id': a['appId']}
            req = urllib.request.Request(f'https://open.feishu.cn/open-apis/im/v1/chats/{chat}/members',
                data=json.dumps(body).encode(), method='POST',
                headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {t}'})
            j = json.loads(urllib.request.urlopen(req, timeout=20).read())
            print(f"  {a['bot']}: code={j.get('code')} {j.get('msg','')}")
        except urllib.error.HTTPError as e:
            print(f"  {a['bot']}: HTTP {e.code} {e.read().decode('utf-8','replace')[:140]}")
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
