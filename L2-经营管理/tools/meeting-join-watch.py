#!/usr/bin/env python3
"""meeting-join-watch.py —— 盯住某个会议号，未开始就等，一开始就入会并发言（不新建会、不离场）

总裁 2026-12-01T16:22「不用重建，进入原来的会 id」。
实测：166/121014 = 会议未开始（会不在进行中），会一直报到主持人进入/开始为止。
"""
import argparse, json, pathlib, sys, time, urllib.request, urllib.error

API = "https://open.feishu.cn/open-apis"
APPS = pathlib.Path('/home/cx/.config/feishu-bridge/apps.json')


def tok(bot):
    cfg = json.loads(APPS.read_text(encoding='utf-8'))
    a = next(x for x in cfg['apps'] if (x.get('bot') or x.get('name')) == bot)
    r = urllib.request.Request(API + "/auth/v3/tenant_access_token/internal",
        data=json.dumps({"app_id": a["appId"], "app_secret": a["appSecret"]}).encode(),
        headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=15).read())["tenant_access_token"]


def post(t, path, body):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json; charset=utf-8", "Authorization": "Bearer " + t}, method="POST")
    try:
        return json.loads(urllib.request.urlopen(req, timeout=25).read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--meeting-no', required=True, help='支持逗号分隔多个会号：轮询逐个试，任一成功即入会')
    ap.add_argument('--bot', default='陈小九c')
    ap.add_argument('--interval', type=int, default=6)
    ap.add_argument('--text', default='【AG 陈小九-CTO（DP）已入会】')
    a = ap.parse_args()
    nos = [x.strip() for x in a.meeting_no.split(',') if x.strip()]
    n = 0
    while True:
        n += 1
        for no in nos:
            try:
                t = tok(a.bot)
                j = post(t, "/vc/v1/bots/join", {"join_type": 1, "join_identify": {"meeting_no": no}})
                code = j.get('code')
                mid = ((j.get('data') or {}).get('meeting') or {}).get('id')
                print(time.strftime('%H:%M:%S'), 'try', n, no, 'code', code, str(j.get('msg'))[:40], 'mid', mid, flush=True)
                if code == 0:
                    m = post(t, "/vc/v1/bots/message", {"meeting_id": mid, "uuid": "cto-auto-%d" % int(time.time()),
                                                       "msg_type": "text", "content": json.dumps({"text": a.text}, ensure_ascii=False)})
                    print('[joined] %s message code %s' % (no, m.get('code')), flush=True)
                    return 0
                if code not in (121014, 121027, 121013):
                    print('[stop] 非"未开始/无权限"类错误，需人看：', code, str(j.get('msg'))[:80], flush=True)
                    return 1
            except Exception as e:
                print('[err]', str(e)[:100], flush=True)
        time.sleep(a.interval)


if __name__ == '__main__':
    sys.exit(main())
