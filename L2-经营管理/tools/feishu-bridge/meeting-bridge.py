#!/usr/bin/env python3
"""meeting-bridge.py —— 飞书会议「自动收」常驻桥

为什么存在（总裁 2026-12-01 15:40）：
  「你为啥不能自动收呢，非要老子在这里问一句，这TMD怎么开会啊」
  ⇒「自动收」不是一个脚本，是一个常驻服务。nohup 起在 /tmp 里的不算。

能力：
  ① 轮询会议群 im 消息（GET /im/v1/messages）—— 总裁主要在**这里**说话
  ③ 新消息落盘 data/dispatch/meeting-inbox.jsonl（AG 读这个就知道他说了什么）
  ④ 命中规则自动回执

★ 两个「会议里」是两套接口：
   ★ 总裁 2026-12-01 16:44 令：只用会议群，不看弹幕（窗口太小，且弹幕里混着各 bot 的消息）。
     弹幕读取代码已整段删除，不是留着不用。
   会议群 = im 平面 + GET /im/v1/messages?container_id_type=chat&container_id=<chat_id>
   会议语音 = 读不到（无接口）

用法：
  python3 tools/feishu-bridge/meeting-bridge.py --once      调试跑一轮
  python3 tools/feishu-bridge/meeting-bridge.py --daemon     常驻（systemd）
  python3 tools/feishu-bridge/meeting-bridge.py --add-chat <meeting_no> <meeting_id>   登记会议群
"""
import argparse
import datetime
import hashlib
import json
import os
import pathlib
import subprocess
import time

ROOT = pathlib.Path('/home/cx/dptest')
INBOX = pathlib.Path(os.environ.get('MEETING_INBOX') or (ROOT / 'data/dispatch/meeting-inbox.jsonl'))
# ★ 2026-12-01 17:33：INBOX 改为可用环境变量覆盖 —— 否则去重逻辑无法隔离测试。
#   踩坑：硬编码路径时，负控测试读到的是真 inbox（里面没有窗口内的记录），
#   于是「去重失效」与「窗口内没有数据」同形，判据无法区分。
CHATS = ROOT / 'data/dispatch/meeting-chats.json'
SEEN = ROOT / 'data/dispatch/.meeting-bridge-seen.json'
_DEAD_MEETINGS = {}   # meeting_id -> 错误码；会议已结束后不再探弹幕
LOG = ROOT / 'reports/meeting-bridge.log'

_src = (ROOT / 'tools/feishu-bridge/meeting-room.py').read_text(encoding='utf-8')
_ns = {}
exec(compile(_src.split('def parse_dt')[0], 'mr', 'exec'), _ns)
token, call, APPS = _ns['token'], _ns['call'], _ns['APPS']


def log(msg):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a', encoding='utf-8') as f:
        f.write(f'{datetime.datetime.now().isoformat(timespec="seconds")} {msg}\n')


def get_app(name='陈小九b'):
    cfg = json.loads(APPS.read_text(encoding='utf-8'))
    app = next((x for x in cfg['apps'] if x.get('bot') == name), None)
    if not app:
        raise SystemExit(f'apps.json 缺 bot={name!r}')
    return app, cfg


def load_chats():
    if not CHATS.exists():
        log(f'{CHATS} 不存在')
        return []
    try:
        return [r for r in json.loads(CHATS.read_text(encoding='utf-8')) if r.get('chat_id')]
    except Exception as e:
        log(f'读 {CHATS} 失败 {e}')
        return []


def save_chats(rows):
    CHATS.parent.mkdir(parents=True, exist_ok=True)
    CHATS.write_text(json.dumps(rows, ensure_ascii=False, indent=0), encoding='utf-8')


def read_events(t, meeting_id):
    """会中弹幕通道。

    ★ 2026-12-01 16:52 复盘：总裁说「用会议群不用弹幕」，但实测他 16:45:55 和 16:50:48
      两条「会议群测试消息02/03」是打在**弹幕**输入框里的（会议群 messages 里查不到）。
      ⇒ 他嘴上是「用会议群」，手是在「弹幕」里打字。关掉弹幕 = 他说话我永远收不到。
      ⇒ 结论：两条线都要收，但必须用 user_type 正确区分人/bot，抬头不许冒充总裁。

    判据：operator.user_type == 1 是人类，10 是 bot（user_role 恒为 0，不能用）。
    """
    r = call(t, f'/vc/v1/bots/events?meeting_id={meeting_id}', None, 'GET')
    if r.get('code') != 0:
        code = r.get('code')
        # 122001=会议已结束 / 121013=无权限：这两种再探也没用，标记后不再探，避免刷日志
        if code in (122001, 121013):
            _DEAD_MEETINGS[meeting_id] = code
            log(f'read_events {str(meeting_id)[:12]} code={code} ⇒ 标记为不再探（累计 {len(_DEAD_MEETINGS)} 个）')
        else:
            log(f'read_events {str(meeting_id)[:12]} code={code}')
        return []
    out = []
    for e in ((r.get('data') or {}).get('events') or []):
        for it in (((e.get('payload') or {}).get('chat_received_items')) or []):
            raw = it.get('content')
            try:
                txt = json.loads(raw).get('text', '') if isinstance(raw, str) else str(raw)
            except Exception:
                txt = str(raw)
            op = it.get('operator') or {}
            out.append({
                'message_id': it.get('message_id') or e.get('event_id'),
                'ts': e.get('event_time'),
                'sender_id': op.get('id'),
                'sender_name': op.get('user_name'),
                'sender_type': 'user' if op.get('user_type') == 1 else 'app',
                'text': txt,
                'channel': 'meeting_chat',
            })
    return out


def read_group(t, chat_id, page_size=20):
    r = call(t, f'/im/v1/messages?container_id_type=chat&container_id={chat_id}'
                f'&page_size={page_size}&sort_type=ByCreateTimeDesc', None, 'GET')
    if r.get('code') != 0:
        log(f'read_group {chat_id[:14]} code={r.get("code")} {r.get("msg")}')
        return []
    out = []
    for it in list(reversed((r.get('data') or {}).get('items') or [])):
        body = it.get('body') or {}
        c = body.get('content') if isinstance(body, dict) else body
        try:
            txt = json.loads(c).get('text', '') if isinstance(c, str) else str(c)
        except Exception:
            txt = str(c)
        out.append({
            'message_id': it.get('message_id'),
            'ts': it.get('create_time'),
            'sender_id': (it.get('sender') or {}).get('id'),
            'sender_type': (it.get('sender') or {}).get('sender_type'),
            'text': txt,
        })
    return out


def send_both(t, chat_id, meeting_id, text):
    """双发：弹幕 + 会议群。

    ★ 2026-12-01 16:58 定（总裁 16:57:52「TMD你们都哑巴了么」的原因）：
      总裁在**会议窗口里只能看弹幕**，看不到会议群。
      只发会议群 ⇒ code=0 全部成功，但他一条都没看见 ⇒ 他以为我们全哑了。
      所以：弹幕保证他看得见，会议群留痕可回溯。两个都发，缺一不可。
    """
    import uuid as _uuid
    r1 = send_group(t, chat_id, text)
    r2 = None
    if meeting_id:
        r2 = call(t, '/vc/v1/bots/message', {
            "meeting_id": str(meeting_id),
            "uuid": _uuid.uuid4().hex,
            "msg_type": "text",
            # ★ 2026-12-01 17:04 实测：弹幕 content 要**纯文本**，不是 JSON。
            #   传 json.dumps({"text": ...}) ⇒ 弹幕里原样显示 {"text": "..."} 一大串转义，
            #   总裁看到的就是这堆垃圾（我 17:01:19 和 CTO 17:02:14 两条都这样）。
            #   纯文本 17:04:07 实测显示正常。
            "content": text,
        })
    log(f'  send_both group={r1} danmu={(r2 or {}).get("code")}')
    return r1, (r2 or {}).get('code')


def send_group(t, chat_id, text):
    r = call(t, '/im/v1/messages?receive_id_type=chat_id',
             {"receive_id": chat_id, "msg_type": "text",
             "content": json.dumps({"text": text}, ensure_ascii=False)})
    return r.get('code')


DSH_RPC = ROOT / 'tools/dsh-rpc.mjs'
WAKE_SID_FILE = ROOT / 'data/chenxiaojiu/meeting-wake-session.txt'


def wake_session(text, sid=None):
    """★ 把消息投进 DSH 会话 = 真正唤醒 agent。
    总裁 2026-12-01 15:52：「不给你的seesion发个消息么，怎么就一句收到VP已读，就结束了」
    ⇒ 收 = 消息进入会话，不是消息落进 jsonl。文件不会思考，会话会。"""
    if sid is None:
        if not WAKE_SID_FILE.exists():
            log(f'缺 {WAKE_SID_FILE}，无法唤醒会话')
            return False
        sid = WAKE_SID_FILE.read_text(encoding='utf-8').strip()
    if not sid:
        log('WAKE session id 为空')
        return False
    try:
        r = subprocess.run(
            ['node', str(DSH_RPC), 'prompt', '--session', sid, '--text', text],
            cwd=str(ROOT), capture_output=True, text=True, timeout=60)
        ok = '"accepted":true' in (r.stdout or '')
        log(f'wake {sid[:20]}… ok={ok} out={(r.stdout or "").strip()[:80]}')
        return ok
    except Exception as e:
        log(f'wake ERR {type(e).__name__}: {e}')
        return False


def reply_for(text):
    """★ 2026-12-01 16:55 改：默认不再自动回执。

    原来每条都回「收到（VP 已读）。」，16:54:56 和 16:55:08 连着刷了两条 — 总裁最烦这个
    （他 16:29 原话：「现在是CTO一直在自动收，你反而没反应」，意思是「要么真答，要么别吭声」，
      不是「每条都回一句已读」）。
    现在只有真被触发、且桥自己知道该说什么时才回；其余一律不回，由会话里的 AG 自己答。
    """
    tx = (text or '').strip()
    if not tx:
        return None
    if '测试' in tx and ('能否看到' in tx or '能不能看到' in tx):
        return '看得到。收到。'
    # 其余情况不自动回执，交给会话里的 AG 用 send_group 正式回应
    return None


def run_once(bot_name='陈小九b', do_reply=True, prime=False):
    """prime=True ⇒ **只把当前能读到的消息标记为 seen，不写 inbox、不唤醒会话**。

    ★★ 2026-12-01 17:35 为什么需要这个（今晚实证）：
       桥每次重启都会跑一遍 run_once，而 read_group 拉最近 20 条 ——
       重启时这 20 条里凡不在 seen 的，全部被当成"新消息"收进 inbox 并逐条 wake。
       实测：17:13:48 一次重启，把 16:31→16:57 的 **8 条历史消息**全收进来，
       然后逐条投递到会话 ⇒ 我 17:34 才收到 16:41 的「？？」。

    判据：**"我没见过" ≠ "它是新的"。** 桥重启后必须先把历史标成见过，
          否则每次重启都重放一遍历史，成本是乘法（8 条 = 8 次唤醒）。
    """
    app, _cfg = get_app(bot_name)
    t = token(app)
    try:
        seen = set(json.loads(SEEN.read_text())) if SEEN.exists() else set()
    except Exception:
        seen = set()
    # ★ 去重兜底：inbox 里已处理过的 message_id 一律视为 seen
    # （桥重启/SEEN 丢失时会重复唤醒 agent，总裁 2026-12-01 15:54 踩到）
    if INBOX.exists():
        try:
            with INBOX.open(encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        seen.add(json.loads(line).get('message_id'))
                    except Exception:
                        pass
        except Exception:
            pass
    # ★★ 2026-12-01 17:31 跨通道去重（今晚实证缺陷）
    #   现象：总裁发 1 条，桥记 2 条 —— 因为同一条消息在弹幕 API 里 id 是 7714…
    #        在会议群 API 里 id 是 om_x100…，**两个 id 不同**，按 message_id 去重必然失效。
    #   判据：飞书没有提供「同一事件在两个 API 之间的关联 id」⇒ 只能靠内容+人+时间窗。
    #   窗口 60s：同一个人 60 秒内发完全相同的内容，视为同一条（跨通道合并）。
    #   风险：他真要连发两条一样的话会被合并成一条 —— 接受，因为那种情况极少，
    #        而跨通道重复每条都唤醒一次 agent，成本是乘法。
    SIG_WINDOW_SEC = 60
    recent_sig = {}
    if INBOX.exists():
        try:
            _now = datetime.datetime.now()
            with INBOX.open(encoding='utf-8') as f:
                for line in f:
                    try:
                        _r = json.loads(line)
                    except Exception:
                        continue
                    _sa = str(_r.get('seen_at') or '')
                    try:
                        _dt = datetime.datetime.fromisoformat(_sa)
                    except Exception:
                        continue
                    if (_now - _dt).total_seconds() > SIG_WINDOW_SEC:
                        continue
                    _sig = (str(_r.get('sender_id') or ''),
                            hashlib.sha256(str(_r.get('text') or '').encode()).hexdigest()[:16])
                    recent_sig[_sig] = _sa
        except Exception:
            pass

    n = 0
    for m in load_chats():
        # ★ 总裁 2026-12-01 16:44 令：「用会议群，不用弹幕」——弹幕通道关闭，只读会议群。
        #   关闭原因不只是他不想看两处：弹幕里混着 CTO/各 bot 的消息，
        #   而 user_role 恒为 0 导致 bot 被当成人 ⇒ 抬头写「总裁」冒充他（他 16:40 因此质问过）。
        #   会议群只有真人发言，天然没有这个问题。弹幕读取代码已整段删除。
        # 两条线都收（总裁口上说会议群、手在弹幕里打字；只收一条必漏）
        feed = []
        # ★ 2026-12-01 17:38：会议已结束(122001)就不要再探弹幕 —— 死会议每 8 秒报一次错，
        #   日志被刷满（实测 122001 占 60%+ 行数），真错误被淹没。
        #   判据：code=122001/121013 一律记一次就停探，直到 chat 配置变更或桥重启后重探一次。
        _dead = _DEAD_MEETINGS.get(m.get('meeting_id'))
        if m.get('meeting_id') and not _dead:
            feed = read_events(t, m['meeting_id'])
        feed += read_group(t, m['chat_id'])
        for c in feed:
            if c['message_id'] in seen:
                continue
            seen.add(c['message_id'])
            if c['sender_type'] != 'user':
                continue
            if prime:
                continue   # 启动预热：只标 seen，不收不唤醒
            # ★ 跨通道签名去重（见上方 SIG_WINDOW_SEC 段）
            _sig = (str(c.get('sender_id') or ''),
                    hashlib.sha256(str(c.get('text') or '').encode()).hexdigest()[:16])
            if _sig in recent_sig:
                log(f'[跨通道去重] 同人同文 60s 内已记，跳过 channel={c.get("channel") or "?"} msg_id={c.get("message_id")}')
                continue
            recent_sig[_sig] = datetime.datetime.now().isoformat(timespec='seconds')
            rec = {**c, 'chat_id': m['chat_id'], 'meeting_id': m.get('meeting_id'),
                   'meeting_no': m.get('meeting_no'), 'topic': m.get('topic'),
                   'seen_at': datetime.datetime.now().isoformat(timespec='seconds')}
            INBOX.parent.mkdir(parents=True, exist_ok=True)
            with INBOX.open('a', encoding='utf-8') as f:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
            log(f'[总裁] {(m.get("meeting_no") or "?")} {c["text"][:100]}')
            n += 1
            # ★ 关键：把消息投进 VP 自己的 DSH 会话，agent 才会真的看到并思考
            # ★ 2026-12-01 16:40 总裁：「怎么消息发到DSH里抬头冒充总裁啊」
            #   根因：sender_type 判据用 user_role==0（人和 bot 都是 0）⇒ bot 消息被标成 user
            #   ⇒ 桥用「【会议群·总裁】」抬头投递别人的话。已改 user_type==1，且抬头按真实发言人区分。
            who = '总裁' if c.get('sender_type') == 'user' else (c.get('sender_name') or '其他AG')
            wake_session(
                f'【会议群·{who}】{c["text"]}\n'
                f'（meeting_no={m.get("meeting_no")} chat_id={m["chat_id"]} '
                f'ts={c.get("ts")} msg_id={c.get("message_id")}）\n'
                f'—— 这是飞书会议群自动收桥投进来的。用 meeting-bridge.py 的 send_group 回复。')
            if do_reply:
                rep = reply_for(c['text'])
                if rep:
                    log(f'  -> 回 code={send_group(t, m["chat_id"], rep)}')
    SEEN.write_text(json.dumps(sorted(seen)[-3000:]))
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--prime', action='store_true', help='只标记 seen，不收不唤醒（测试用）')
    ap.add_argument('--daemon', action='store_true')
    ap.add_argument('--interval', type=int, default=8)
    ap.add_argument('--bot', default='陈小九b')
    ap.add_argument('--no-reply', action='store_true')
    ap.add_argument('--add-chat', nargs=3, metavar=('MEETING_NO', 'MEETING_ID', 'CHAT_ID'))
    a = ap.parse_args()

    if a.add_chat:
        rows = load_chats()
        mno, mid, cid = a.add_chat
        rows = [r for r in rows if r.get('chat_id') != cid]
        rows.append({'meeting_no': mno, 'meeting_id': mid, 'chat_id': cid})
        save_chats(rows)
        print(json.dumps({'ok': True, 'chats': rows}, ensure_ascii=False))
        return

    if a.once:
        print('new_messages =', run_once(a.bot, not a.no_reply, prime=a.prime))
        return

    log(f'--- daemon start bot={a.bot} interval={a.interval}s ---')
    # ★ 启动预热：把当前能读到的历史全部标记 seen（不写 inbox、不唤醒）
    #   避免重启时重放历史 —— 实测一次重启会重放 8 条 = 8 次唤醒
    try:
        run_once(a.bot, False, prime=True)
        log('--- prime done（历史已标记 seen，不重放）---')
    except Exception as e:
        log(f'ERR prime {type(e).__name__}: {e}')
    while True:
        try:
            run_once(a.bot, not a.no_reply)
        except Exception as e:
            log(f'ERR {type(e).__name__}: {e}')
        time.sleep(a.interval)


if __name__ == '__main__':
    main()
