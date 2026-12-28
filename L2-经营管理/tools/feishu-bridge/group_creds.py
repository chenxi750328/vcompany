#!/usr/bin/env python3
"""group_creds.py —— 群发用凭据：优先 apps.json 里配置的机器人（默认 陈小九a），否则回落 creds.json

背景：2026-10-07 由 ag-jianghu-dsh 建的群已把群主转给总裁；dsh 即将退群，
      群发（镜像/CCB 卡片/决策页）必须改用仍在群内的机器人（陈小九a 等）。
"""
import json, pathlib

APPS = pathlib.Path('/home/cx/.config/feishu-bridge/apps.json')
CREDS = pathlib.Path('/home/cx/.config/feishu-bridge/creds.json')
GROUPS = pathlib.Path('/home/cx/.config/feishu-bridge/groups.json')


def group_creds() -> dict:
    try:
        cfg = json.loads(APPS.read_text(encoding='utf-8'))
        want = json.loads(GROUPS.read_text(encoding='utf-8')).get('postApp', '陈小九a')
        for a in cfg.get('apps', []):
            if a.get('bot') == want and a.get('appId') and a.get('appSecret'):
                return {'appId': a['appId'], 'appSecret': a['appSecret'], 'source': f"apps.json:{want}"}
    except Exception:
        pass
    c = json.loads(CREDS.read_text(encoding='utf-8'))
    c['source'] = 'creds.json(ag-jianghu-dsh)'
    return c


if __name__ == '__main__':
    c = group_creds()
    print(json.dumps({'source': c['source'], 'appId': c['appId'][:16] + '…'}, ensure_ascii=False))
