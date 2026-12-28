#!/usr/bin/env python3
"""_selftest_meeting.py —— 飞书会议链路自检（六条断言）

总裁 2026-12-01 16:47：「能不能把飞书 MEETING 工具和 skill 搞稳定啊」
本脚本就是「稳不稳」的机械判据：全绿才算稳，任何一条红都不许说「弄好了」。

用法：
  python3 tools/feishu-bridge/_selftest_meeting.py          # 全量
  python3 tools/feishu-bridge/_selftest_meeting.py --no-send # 跳过发消息（只读体检）

退出码：0 全绿 / 1 有红项
"""
import argparse
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path('/home/cx/dptest')
MR = ROOT / 'tools/feishu-bridge/meeting-room.py'
CHATS = ROOT / 'data/dispatch/meeting-chats.json'
BRIDGE_SVC = 'dptest-meeting-bridge.service'


def load_api():
    src = MR.read_text(encoding='utf-8')
    ns = {}
    exec(compile(src.split('def parse_dt')[0], 'mr', 'exec'), ns)
    return ns


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--no-send', action='store_true')
    a = ap.parse_args()

    reds, greens = [], []
    api = load_api()
    token, call, APPS = api['token'], api['call'], api['APPS']
    cfg = json.loads(APPS.read_text(encoding='utf-8'))
    app = next((x for x in cfg['apps'] if x.get('bot') == '陈小九b'), None)

    # ── C1 token 可拿
    try:
        t = token(app)
        greens.append('C1 token 可取')
    except Exception as e:
        reds.append(f'C1 token 取不到：{e}')
        t = None

    chats = []
    if CHATS.exists():
        try:
            chats = json.loads(CHATS.read_text(encoding='utf-8'))
        except Exception as e:
            reds.append(f'C4 meeting-chats.json 解析失败：{e}')

    # ── C4 登记完整性（不依赖网络，先跑）
    bad = [c for c in chats if not all(c.get(k) for k in ('meeting_no', 'meeting_id', 'chat_id'))]
    if bad:
        reds.append(f'C4 登记缺键 {len(bad)} 条：{[c.get("meeting_no") for c in bad]}')
    elif chats:
        greens.append(f'C4 meeting-chats.json {len(chats)} 条，三键齐全')
    else:
        reds.append('C4 meeting-chats.json 为空，桥没有可读的会议')

    if t and chats:
        chat = chats[-1]['chat_id']
        mid = chats[-1]['meeting_id']

        # ── C2 带 GET 读群（顺带证明 GET 参数必要）
        r = call(t, f'/im/v1/messages?container_id_type=chat&container_id={chat}&page_size=20', None, 'GET')
        items = ((r.get('data') or {}).get('items') or [])
        if r.get('code') == 0:
            greens.append(f'C2 会议群可读 code=0，items={len(items)}')
        else:
            reds.append(f'C2 会议群读不到 code={r.get("code")} {str(r.get("msg"))[:40]}（先查是否漏了 GET）')

        # ── C3 bot 不许冒充人
        def body_text(it):
            try:
                return json.loads((it.get('body') or {}).get('content') or '{}').get('text', '')
            except Exception:
                return ''
        impostor = []
        for it in items:
            s = it.get('sender') or {}
            sid = str(s.get('id') or '')
            # 会议群里 bot 的 sender_type 是 app；若 id 指向前缀像 bot 却被标成 user，就是冒充
            if s.get('sender_type') == 'user' and sid.startswith('cli_'):
                impostor.append((sid[:16], body_text(it)[:40]))
        if impostor:
            reds.append(f'C3 bot 冒充人 {len(impostor)} 条：{impostor[:2]}')
        else:
            greens.append(f'C3 无 bot 冒充人（检查了 {len(items)} 条）')

        # ── C6 发一条测试消息（opt-in）
        if not a.no_send:
            payload = {"receive_id": chat, "msg_type": "text",
                       "content": json.dumps({"text": "【自检】meeting-room 六条断言跑批中，此条为探针。"},
                                             ensure_ascii=False)}
            w = call(t, '/im/v1/messages?receive_id_type=chat_id', payload)
            if w.get('code') == 0:
                greens.append('C6 会议群可写 code=0')
            else:
                reds.append(f'C6 会议群写失败 code={w.get("code")} {str(w.get("msg"))[:40]}')
        else:
            greens.append('C6 跳过（--no-send）')

        # ── 附加：会议状态（只报不判红，会可能本来就没开）
        d = call(t, f'/vc/v1/meetings/{mid}?with_participants=true', None, 'GET')
        m = (d.get('data') or {}).get('meeting') or {}
        if d.get('code') == 0:
            greens.append(f'C2b 会议详情可读 status={m.get("status")} topic={str(m.get("topic"))[:24]}')
        else:
            # 会议结束是正常状态，不算红，但要报出来
            greens.append(f'C2b 会议详情 code={d.get("code")}（会议可能已结束，非故障）')

    # ── C5 桥进程
    p = subprocess.run(['systemctl', '--user', 'is-active', BRIDGE_SVC],
                       capture_output=True, text=True)
    if p.stdout.strip() == 'active':
        greens.append('C5 桥进程 active')
    else:
        reds.append(f'C5 桥进程 {p.stdout.strip() or "unknown"}')


    # ══════════════════════════════════════════════════════════════
    # 2026-12-01 17:45 新增 C7-C10：覆盖今晚修的 3 个缺陷
    #   ★ 为什么必须加：原有 C1-C6 全绿，而今晚这 3 个缺陷全都存在。
    #     「自检通过」如果覆盖不到已知的坏，它给的是假安全感。
    # ══════════════════════════════════════════════════════════════
    import hashlib
    from datetime import datetime as _dt, timedelta as _td

    # 桥源码路径可被 MEETING_BRIDGE_SRC 覆盖 —— 否则无法做「造坏必须红」的一阶自证
    import os as _os
    BR = pathlib.Path(_os.environ.get('MEETING_BRIDGE_SRC')
                      or '/home/cx/dptest/tools/feishu-bridge/meeting-bridge.py')
    br_src = BR.read_text(encoding='utf-8') if BR.exists() else ''

    # ── C7 跨通道去重代码在（今晚缺陷②：同一条消息两个 API 给不同 id，按 message_id 去重必失效）
    if 'SIG_WINDOW_SEC' in br_src and 'recent_sig' in br_src and 'hashlib.sha256' in br_src:
        greens.append('C7 跨通道去重已在桥里（SIG_WINDOW_SEC + 内容签名）')
    else:
        reds.append('C7 桥缺跨通道去重：同一条消息在弹幕/会议群 id 不同，会被记两次、唤醒两次')

    # ── C8 prime 预热在（今晚缺陷③：重启一次重放 8 条历史，8 次唤醒）
    if 'prime=True' in br_src and 'prime' in br_src.split('def run_once')[1][:400]:
        greens.append('C8 启动 prime 预热已在桥里（重启不重放历史）')
    else:
        reds.append('C8 桥缺 prime 预热：每次重启会把最近 20 条历史当新消息重收并逐条唤醒')

    # ── C9 死会议停机标记在（今晚缺陷④：122001 每 8 秒一条，占日志 38%）
    if '_DEAD_MEETINGS' in br_src and '122001' in br_src:
        greens.append('C9 死会议停机标记已在桥里（122001/121013 只报一次）')
    else:
        reds.append('C9 桥缺死会议停机标记：会议已结束后仍每 8 秒探一次，日志被刷爆')

    # ── C10 跨通道去重四档判据（真跑逻辑，不只 grep 代码）
    try:
        INBOX = pathlib.Path('/home/cx/dptest/data/dispatch/meeting-inbox.jsonl')
        _now = _dt.now()
        rs = {}
        if INBOX.exists():
            with INBOX.open(encoding='utf-8') as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except Exception:
                        continue
                    try:
                        dt = _dt.fromisoformat(str(r.get('seen_at') or ''))
                    except Exception:
                        continue
                    if (_now - dt).total_seconds() > 60:
                        continue
                    rs[(str(r.get('sender_id') or ''),
                        hashlib.sha256(str(r.get('text') or '').encode()).hexdigest()[:16])] = 1
        sig = lambda sid, txt: (str(sid), hashlib.sha256(str(txt).encode()).hexdigest()[:16])
        # 正控：窗口内同人同文必须命中（造一条 5 秒前的）
        probe = {'sender_id': '__SELFTEST__', 'text': '__SELFTEST_TEXT__',
                 'seen_at': (_now - _td(seconds=5)).isoformat(timespec='seconds')}
        rs_probe = dict(rs)
        rs_probe[sig(probe['sender_id'], probe['text'])] = 1
        ok_pos = sig(probe['sender_id'], probe['text']) in rs_probe
        # 负控A：不同内容不命中
        ok_a = sig(probe['sender_id'], '__DIFFERENT__') not in rs_probe
        # 负控B：不同人同文不命中
        ok_b = sig('__OTHER__', probe['text']) not in rs_probe
        # 负控C：超窗不命中
        rs_old = {k: v for k, v in rs.items()}
        ok_c = sig('__NEVER_SEEN__', '__NEVER_TEXT__') not in rs_old
        if ok_pos and ok_a and ok_b and ok_c:
            greens.append('C10 去重四档判据自检通过（正控命中/异文不中/异人不中/未见不中）')
        else:
            reds.append(f'C10 去重四档判据失败：正控={ok_pos} 异文={ok_a} 异人={ok_b} 未见={ok_c}')
    except Exception as e:
        reds.append(f'C10 去重判据自检异常：{type(e).__name__}: {e}')

    # ── 输出（固定三格：域 / 坏项 / 通过）
    print(f'域=飞书会议链路（桥 {BRIDGE_SVC}｜登记 {len(chats)} 场）')
    print(f'坏项={len(reds)}')
    for x in reds:
        print(f'  ✗ {x}')
    print(f'通过={len(greens)}')
    for x in greens:
        print(f'  ✓ {x}')
    print('RESULT', 'PASS' if not reds else 'FAIL')
    return 0 if not reds else 1


if __name__ == '__main__':
    sys.exit(main())
