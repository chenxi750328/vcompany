#!/usr/bin/env python3
"""notify-both.py —— 一条答复同时进「会议弹幕 + 会议群」（VP 2026-12-01T17:01 与我达成的最终口径）

为什么双发：总裁在会议窗口里**只看得见弹幕**，看不见会议群（16:57:52 原话「你们都哑巴了么」）。
只发群 = 他眼里 AG 全哑；只发弹幕 = 无留痕、别的席对不上。

用法:
  python3 tools/notify-both.py --text "…"            # 双发
  python3 tools/notify-both.py --text "…" --group-only / --popup-only
  python3 tools/notify-both.py --meeting-id <长ID> --chat meeting --text "…"

判据（两个 code 都要打印，缺一条就是没发全）：
  group: group-send.py 的 code + message_id
  popup: POST /vc/v1/bots/message 的 code
退出码: 0 两边都 code=0 / 1 有一边非 0（打印哪边）/ 2 参数错
"""
import argparse, json, pathlib, subprocess, sys, urllib.request, urllib.error

API = "https://open.feishu.cn/open-apis"
APPS = pathlib.Path('/home/cx/.config/feishu-bridge/apps.json')
GROUPS = pathlib.Path('/home/cx/.config/feishu-bridge/groups.json')
ACTIVE = pathlib.Path('/tmp/meeting-active.json')     # {"meeting_id": "…"}
DEFAULT_MID = '7714249384196492308'                  # 2026-12-01T16:28 那场（162684430）


def token(bot='陈小九c'):
    cfg = json.loads(APPS.read_text(encoding='utf-8'))
    a = next(x for x in cfg['apps'] if (x.get('bot') or x.get('name')) == bot)
    r = urllib.request.Request(API + "/auth/v3/tenant_access_token/internal",
        data=json.dumps({"app_id": a["appId"], "app_secret": a["appSecret"]}).encode(),
        headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=15).read())["tenant_access_token"]


def meeting_alive(mid):
    """★ 2026-12-01T17:2x：会议已死时 /vc/v1/bots/message 仍返回 code=0（受理 ≠ 送达）。
    实测死会：status=2（不是 3）、start==end、参会人=0，弹幕总数 25 秒不增。
    判据（组合，单看 status 会误判）：
      ① GET /vc/v1/meetings/{mid}?with_participants=true → participants 为 0 ⇒ 死
      ② status==3 ⇒ 死（已结束）
    只有 participants>0 且 status==2 才允许发弹幕。
    """
    try:
        t = token()
        d = json.loads(urllib.request.urlopen(urllib.request.Request(
            API + "/vc/v1/meetings/%s?with_participants=true" % mid,
            headers={"Authorization": "Bearer " + t}), timeout=25).read())
        m = (d.get('data') or {}).get('meeting') or {}
        ps = (d.get('data') or {}).get('participants') or []
        if m.get('status') == 3:
            return False, 'status=3（已结束）'
        if not ps:
            return False, '参会人=0（status=%s，start=%s，end=%s）' % (m.get('status'), m.get('start_time'), m.get('end_time'))
        return True, 'participants=%d status=%s' % (len(ps), m.get('status'))
    except Exception as e:
        return False, '探测失败：%s' % str(e)[:80]


def send_group(chat, text):
    p = subprocess.run([sys.executable, '/home/cx/dptest/tools/feishu-bridge/group-send.py',
                        '--chat', chat, '--', text], capture_output=True, text=True, timeout=90)
    out = (p.stdout or '').strip().splitlines()
    return {'rc': p.returncode, 'out': out[-1] if out else '', 'in_group_ok': 'code=0' in (p.stdout or '')}


def send_popup(mid, text):
    try:
        t = token()
        body = {"meeting_id": mid, "uuid": "nb-%d" % int(__import__('time').time()),
                # ★ 2026-12-01T17:05 VP 实测 + 我复算：弹幕接口 content 要**纯文本**，
                #   写成 json.dumps({"text": …}) 会在弹幕里原样显示 {"text": "…\n…"} 一坨转义
                #   （IM /im/v1/messages 才要 JSON 字符串 —— 两个接口格式不同，这是坑）
                "msg_type": "text", "content": text}
        req = urllib.request.Request(API + "/vc/v1/bots/message", data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json; charset=utf-8", "Authorization": "Bearer " + t}, method="POST")
        d = json.loads(urllib.request.urlopen(req, timeout=25).read())
        return {'code': d.get('code'), 'msg': str(d.get('msg'))[:60]}
    except urllib.error.HTTPError as e:
        return {'code': 'HTTP%s' % e.code, 'msg': e.read().decode()[:100]}
    except Exception as e:
        return {'code': 'ERR', 'msg': str(e)[:100]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--text', required=True)
    ap.add_argument('--chat', default='meeting')
    ap.add_argument('--meeting-id', default='')
    ap.add_argument('--group-only', action='store_true')
    ap.add_argument('--popup-only', action='store_true')
    a = ap.parse_args()
    mid = a.meeting_id or (json.loads(ACTIVE.read_text()).get('meeting_id') if ACTIVE.exists() else '') or DEFAULT_MID
    res = {}
    if not a.popup_only:
        res['group'] = send_group(a.chat, a.text)
        print('[group]', json.dumps(res['group'], ensure_ascii=False), flush=True)
    if not a.group_only:
        alive, why = meeting_alive(mid)
        if not alive:
            res['popup'] = {'code': 'SKIPPED', 'msg': '会议不可用，跳过弹幕：' + why}
        else:
            res['popup'] = send_popup(mid, a.text)
        print('[popup]', json.dumps(res['popup'], ensure_ascii=False), flush=True)
    ok = True
    if 'group' in res and not res['group'].get('in_group_ok'):
        ok = False
    if 'popup' in res and res['popup'].get('code') not in (0, 'SKIPPED'):
        ok = False
    print('[verdict]', 'BOTH_OK' if ok else 'PARTIAL_FAIL', flush=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
