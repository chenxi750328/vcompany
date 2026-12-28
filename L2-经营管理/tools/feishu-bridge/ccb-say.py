#!/usr/bin/env python3
"""ccb-say.py —— 任意 AG 一条命令提交立场/意见并同步到协作群。
用法: ccb-say.py "<AG名>" "<#ccb 立场 CCB-20261007-1 同意 理由…>"
"""
import json, subprocess, sys, pathlib, urllib.request
AG, CMD = sys.argv[1], sys.argv[2]
out = subprocess.run(["python3", "/home/cx/dptest/tools/feishu-bridge/ccb.py", "--handle", CMD, "--from", AG],
                     capture_output=True, text=True).stdout
cred = json.load(open('/home/cx/.config/feishu-bridge/creds.json'))
g = json.load(open('/home/cx/.config/feishu-bridge/groups.json'))
def tok():
    r = urllib.request.Request('https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal',
        data=json.dumps({'app_id':cred['appId'],'app_secret':cred['appSecret']}).encode(), headers={'Content-Type':'application/json'})
    return json.load(urllib.request.urlopen(r, timeout=15))['tenant_access_token']
T = tok()
sent = 0
for line in out.strip().splitlines():
    if not line.strip(): continue
    m = json.loads(line)
    body = {"receive_id": g['main'], "msg_type": "interactive" if m["type"] == "card" else "text",
            "content": json.dumps(m["payload"] if m["type"] == "card" else {"text": m["payload"]}, ensure_ascii=False)}
    req = urllib.request.Request('https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id',
        data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type':'application/json','Authorization': f'Bearer {T}'})
    j = json.load(urllib.request.urlopen(req, timeout=20))
    sent += 1 if j.get('code') == 0 else 0
    print(f"  {'sent' if j.get('code')==0 else 'FAIL'}: {m['type']} {(m['payload'] if m['type']=='text' else m['payload']['header']['title']['content'])[:70]}")
print(f"  共发送 {sent} 条到群")
