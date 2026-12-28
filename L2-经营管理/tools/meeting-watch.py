#!/usr/bin/env python3
"""meeting-watch.py —— 会议群自动收信：群里有新消息 ⇒ 唤醒本会话一轮（不靠总裁喊）

总裁 2026-12-01T15:4x：「你为啥不能自动收呢，非要老子在这里问一句，这 TMD 怎么开会啊」
根因：DSH 会话不会自己醒来；im 群消息可读（GET /im/v1/messages container_id_type=chat），
      但「读到」需要有人把消息推进会话 ⇒ 本脚本补这一段，不新增机制。
用法: python3 tools/meeting-watch.py [--chat meeting] [--interval 5] [--once]
游标: /tmp/meeting-watch-<chat>.json（create_time 毫秒，处理过就前进）
只对**人**（sender.id 以 ou_ 开头）发言醒来；bot 之间不互喂（否则会自激）。
"""
import argparse, json, os, pathlib, subprocess, sys, time, urllib.request, urllib.error

# ★ 2026-12-01T15:5x 自伤：--once 试跑把 3 条历史消息各唤醒一次（总裁看到的是"重放"）。
#   硬闸：同一 (chat, ts) 唤醒过后永久去重；补历史必须显式 --replay --since HH:MM。
DEDUP = pathlib.Path('/tmp/meeting-watch-dedup.json')

API = "https://open.feishu.cn/open-apis"
GROUPS = pathlib.Path('/home/cx/.config/feishu-bridge/groups.json')
APPS = pathlib.Path('/home/cx/.config/feishu-bridge/apps.json')
SID = 'session-f601be3a-e19a-4cdd-9925-d5f1dae074d6'   # 本会话（CTO/DP）


def tok(bot='陈小九c'):
    cfg = json.loads(APPS.read_text(encoding='utf-8'))
    a = next(x for x in cfg['apps'] if (x.get('bot') or x.get('name')) == bot)
    r = urllib.request.Request(API + "/auth/v3/tenant_access_token/internal",
        data=json.dumps({"app_id": a["appId"], "app_secret": a["appSecret"]}).encode(),
        headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=15).read())["tenant_access_token"]


def _get_with_retry(url, tok, tries=3, backoff=2):
    """★ 2026-12-01T16:3x：飞书偶发 HTTP 500 ⇒ 原来直接抛，主循环空转（对外表现="我不回话"）。加退避重试。"""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"Authorization": "Bearer " + tok})
            return json.loads(urllib.request.urlopen(req, timeout=20).read())
        except urllib.error.HTTPError as e:
            last = e
            time.sleep(backoff * (i + 1))
        except Exception as e:
            last = e
            time.sleep(backoff * (i + 1))
    raise last


def fetch(t, cid, n=20):
    u = API + "/im/v1/messages?container_id_type=chat&container_id=%s&sort_type=ByCreateTimeDesc&page_size=%d" % (cid, n)
    d = _get_with_retry(u, t)
    return (d.get('data') or {}).get('items') or []


def read_events(t, meeting_id):
    """会中「文字」通道（总裁 2026-12-01T16:3x 在弹幕里打字，我原来完全收不到）。

    ★ 会议里有两套文字接口，不能只接一条：
      会议群 = GET /im/v1/messages?container_id_type=chat&container_id=<chat_id>
      弹幕   = GET /vc/v1/bots/events?meeting_id=<长ID>      ← 本函数（**只读，不发**）
    实测 2026-12-01T16:43：返回 10 条，含总裁 16:31:24 / 16:32:59 / 16:40:28 / 16:41:44 原话。
    语音收不到：transcript/minutes/participants 全 404，recording 需会议结束后（122001）。
    """
    u = API + "/vc/v1/bots/events?meeting_id=" + str(meeting_id)
    try:
        d = _get_with_retry(u, t)
    except Exception as e:
        print('[events] err %s' % str(e)[:100], flush=True)
        return []
    if d.get('code') != 0:
        print('[events] code=%s %s' % (d.get('code'), str(d.get('msg'))[:60]), flush=True)
        return []
    out = []
    for e in ((d.get('data') or {}).get('events') or []):
        for it in ((e.get('payload') or {}).get('chat_received_items') or []):
            raw = it.get('content')
            try:
                txt = json.loads(raw).get('text', '') if isinstance(raw, str) else str(raw)
            except Exception:
                txt = str(raw)
            op = it.get('operator') or {}
            out.append({'kind': '弹幕', 'ts': e.get('event_time'), 'sender': op.get('id') or '',
                        'name': op.get('user_name') or '', 'text': txt,
                        'mid': it.get('message_id') or e.get('event_id') or ''})
    return out


def text_of(m):
    try:
        return json.loads(m.get('body', {}).get('content', '')).get('text', '')
    except Exception:
        return ''


def iso_ms(ts):
    """2026-12-01T16:31:24+08:00 → epoch ms（弹幕 event_time 是字符串，群是毫秒，单位不同别混）"""
    import datetime
    try:
        return int(datetime.datetime.strptime(ts[:19], '%Y-%m-%dT%H:%M:%S')
                   .replace(tzinfo=datetime.timezone(datetime.timedelta(hours=8))).timestamp() * 1000)
    except Exception:
        return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--chat', default='meeting')
    ap.add_argument('--interval', type=int, default=5)
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--replay', action='store_true', help='允许补历史（默认只建基线、不补）')
    ap.add_argument('--since', default='', help='--replay 时必须给 HH:MM，限定补的范围')
    ap.add_argument('--dry', action='store_true', help='只打印会唤醒什么，不真唤醒')
    ap.add_argument('--meeting-id', default=os.environ.get('MEETING_ID', ''),
                    help='会中弹幕长 meeting_id（给了就同时读弹幕；默认取环境变量 MEETING_ID）')
    a = ap.parse_args()
    g = json.loads(GROUPS.read_text(encoding='utf-8'))
    cid = g.get(a.chat, a.chat)
    ev_cur = pathlib.Path('/tmp/meeting-watch-events.json')
    last_ev = int(json.loads(ev_cur.read_text()).get('last_ev', 0)) if ev_cur.exists() else 0
    cur_path = pathlib.Path('/tmp/meeting-watch-%s.json' % a.chat)
    cur = json.loads(cur_path.read_text()) if cur_path.exists() else {}
    last = int(cur.get('last_create_time', 0))
    # 首跑：只记基线，不补历史（避免一上来唤醒一堆旧消息）
    first = last == 0 and not a.replay
    done = set(json.loads(DEDUP.read_text())) if DEDUP.exists() else set()
    since_ms = 0
    if a.replay:
        if not a.since:
            print('[watch] --replay 必须带 --since HH:MM（防再次重放历史）', flush=True)
            return
        h, m = a.since.split(':')
        tm = time.localtime()
        since_ms = int(time.mktime((tm.tm_year, tm.tm_mon, tm.tm_mday, int(h), int(m), 0, 0, 0, -1))) * 1000
        last = min(last, since_ms) if last else since_ms
    print('[watch] chat=%s cid=%s interval=%ss sid=%s first=%s meeting_id=%s' % (a.chat, cid, a.interval, SID[-12:], first, a.meeting_id or '-'), flush=True)
    while True:
        try:
            t = tok()
            items = fetch(t, cid)
            humans = []
            for m in reversed(items):                       # 时间正序
                ct = int(m.get('create_time', '0'))
                sidr = ((m.get('sender') or {}).get('id') or '')
                if ct <= last:
                    continue
                last = ct
                if not sidr.startswith('ou_'):
                    continue                                 # bot 发言不触发（防自激）
                key = '%s:%d' % (a.chat, ct)
                if key in done or (since_ms and ct < since_ms):
                    continue                                 # 已唤醒过 / 不在 --since 范围
                done.add(key)
                humans.append((ct, text_of(m)))
            cur_path.write_text(json.dumps({'last_create_time': last}))
            # —— 弹幕（文字）通道：只读，不往里发（总裁 2026-12-01T16:45：发言只走会议群）——
            if a.meeting_id:
                # ★ 2026-12-01T16:5x 自伤：外部改游标文件被我内存里的旧值写回覆盖 ⇒ 旧弹幕反复唤醒。
                #   现在每轮**先读文件**，取 max(文件, 内存)；外部把它改大 = 立即生效。
                try:
                    _disk = int(json.loads(ev_cur.read_text()).get('last_ev', 0)) if ev_cur.exists() else 0
                    if _disk > last_ev:
                        last_ev = _disk
                except Exception:
                    pass
                for ev in read_events(t, a.meeting_id):
                    ems = iso_ms(ev['ts'] or '')
                    nm = (ev.get('name') or '')
                    if not ems or ems <= last_ev:
                        continue
                    if nm.startswith('chenxiaojiu'):
                        continue                                     # 机器人自己的话不触发
                    last_ev = ems
                    key = 'ev:%s' % (ev.get('mid') or ems)
                    if key in done:
                        continue
                    done.add(key)
                    if not ev['text'].strip():
                        continue
                    if a.dry:
                        print('[dry] 弹幕会唤醒 %s %s' % (ev['ts'], ev['text'][:50].replace(chr(10), ' ')), flush=True)
                        continue
                    prompt = ('【会议弹幕自动收信·meeting-watch】实名发言人在会中弹幕打字（%s，%s）：\n"""%s"""\n'
                              '按纪律：**回复发到会议群** `python3 tools/feishu-bridge/group-send.py --chat meeting "…"`'
                              '（弹幕一条不发），再在本会话回报一句。' % (ev['ts'], ev.get('name') or '', ev['text']))
                    subprocess.run(['node', '/home/cx/dptest/tools/dsh-rpc.mjs', 'prompt', '--session', SID, '--text', prompt],
                                   capture_output=True, text=True, timeout=120)
                    print('[wake-弹幕] %s %s' % (ev['ts'], ev['text'][:40].replace(chr(10), ' ')), flush=True)
                ev_cur.write_text(json.dumps({'last_ev': last_ev}))
            if first:
                print('[watch] 基线已建 last=%d（历史 %d 条不补）' % (last, len(items)), flush=True)
                first = False
            DEDUP.write_text(json.dumps(sorted(done)))
            for ct, txt in humans:
                if not txt.strip():
                    continue
                if a.dry:
                    print('[dry] 会唤醒 ts=%d %s' % (ct, txt[:50].replace(chr(10), ' ')), flush=True)
                    continue
                prompt = ('【会议群自动收信·meeting-watch】总裁/人在会议群 oc_3442… 发言（ts=%d）：\n"""%s"""\n'
                          '请按要求：先在会议群用 `python3 tools/feishu-bridge/group-send.py --chat meeting "…"` 回答（精简、带命令），'
                          '再在本会话回报一句。不要反问、不要说"收到了"。' % (ct, txt))
                subprocess.run(['node', '/home/cx/dptest/tools/dsh-rpc.mjs', 'prompt', '--session', SID, '--text', prompt],
                               capture_output=True, text=True, timeout=120)
                print('[wake] ts=%d text=%s' % (ct, txt[:40].replace('\n', ' ')), flush=True)
        except Exception as e:
            print('[watch] err %s（10s 后重试，不退出）' % str(e)[:120], flush=True)
            time.sleep(10)
        if a.once:
            return
        time.sleep(a.interval)


if __name__ == '__main__':
    main()
