#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ag-status.py —— 一个 AG 现在到底是什么状态（按会话日志事件判，不猜、不看体积）。

判据来源（都是 DSH 自己写的事件，不是我推断）：
  turn/start · step/start      有没有新轮次在起
  assistant/attempt            有没有真的尝试；usage.in/out 是否为 0（0 = 一个字都没吐）
  llm/retry · llm/retry-started  什么时候重试、重试到第几次、provider 是谁
  turn/end.reason.kind/error    这一轮**为什么结束**（error 文本就是根因，比如 429）
  model/selection              当前路由到哪个 provider/model
  user/message                 队列里还有没有没被消费的消息

用法：
  python3 tools/ag-status.py --seat 陈正齐
  python3 tools/ag-status.py --seat 陈正齐 --tail 800 --json
退出码：0 正常（最近 turn 有输出）/ 1 异常（最近 turn 以 error 结束 / 有 live turn 但长时间 0 输出）
"""
import argparse, datetime, json, os, re, subprocess, sys

BASE = '/home/cx/dptest'
SESS_ROOT = '/home/cx/.dsh-02/sessions/--home-cx-dptest--'


def seat_session(seat):
    clones = json.load(open(f'{BASE}/config/agnet/clones.json', encoding='utf-8')).get('clones') or []
    for c in clones:
        if c.get('seat') == seat or c.get('clone_id') == seat:
            return c.get('seat'), c.get('clone_id'), c.get('sid_current')
    return None, None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seat', default='')
    ap.add_argument('--sid', default='')
    ap.add_argument('--tail', type=int, default=400)
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()
    seat, clone, sid = seat_session(a.seat) if a.seat else (None, None, None)
    if a.sid:
        sid = a.sid
        seat, clone = seat or a.sid, clone or 'by-sid'
    if not sid:
        print(f'未登记的席位/分身：{a.seat}'); return 2
    path = os.path.join(SESS_ROOT, f"session-{sid.replace('session-', '')}", 'session.v4.jsonl.zstd')
    if not os.path.exists(path):
        print(f'会话文件不存在：{path}'); return 2
    p = subprocess.run(['zstd', '-dc', path], capture_output=True)
    lines = p.stdout.decode('utf-8', 'replace').splitlines()
    evs = []
    for line in lines[-a.tail:]:
        try:
            evs.append(json.loads(line))
        except Exception:
            pass
    def ts(e):
        t = e.get('time')
        return datetime.datetime.fromtimestamp(t / 1000).astimezone() if t else None
    last_turn, live_turn = None, None
    last_end, last_attempt, last_assistant, last_model = None, None, None, None
    retries, zero_usage = 0, 0
    for e in evs:
        t, d = e.get('type'), (e.get('data') or {})
        if t == 'turn/start':
            live_turn = d.get('turn'); last_turn = d.get('turn')
        elif t == 'turn/end':
            last_end = e; live_turn = None
        elif t == 'assistant/attempt':
            last_attempt = e
            try:
                u = [c.get('chunk', {}).get('usage', {}) for c in (d.get('stream') or []) if c.get('chunk', {}).get('type') == 'usage']
                if u and (u[-1].get('outputTokens') or 0) == 0:
                    zero_usage += 1
            except Exception:
                pass
        elif t == 'llm/retry':
            retries += 1
        elif t == 'assistant/message':
            last_assistant = e
        elif t == 'model/selection':
            last_model = d
    # 2026-11-24 17:45：日志里能推出 live_turn，但"缺 turn/end"也会让它永久 live（实测陈正齐 turn 182）。
    # 网关的 running 位才是调度器真用的判据 ⇒ 必须交叉核验，否则把悬空当"在跑"。
    gw_running = None
    try:
        q = subprocess.run(["node", BASE + "/tools/dsh-rpc.mjs", "list"],
                           capture_output=True, text=True, timeout=90)
        for line in (q.stdout or "").splitlines():
            if line.split("\t")[0] == sid:
                for f in line.split("\t"):
                    if f.startswith("running="):
                        gw_running = (f.split("=", 1)[1].strip().lower() == "true")
                break
    except Exception:
        gw_running = None
    if live_turn is not None and gw_running is False:
        hung_turn, live_turn = live_turn, None     # 悬空 turn：日志没写 turn/end，网关说没在跑

    reason, err = None, None
    if last_end:
        r = (last_end.get('data') or {}).get('reason') or {}
        reason = r.get('kind')
        if isinstance(r.get('error'), dict):
            err = (r['error'].get('message') or '')[:300]
        elif r.get('error'):
            err = str(r['error'])[:300]
    out = {'seat': seat, 'clone': clone, 'sid': sid, 'events_scanned': len(evs),
           'last_turn': last_turn, 'live_turn': live_turn,
           'gateway_running': gw_running, 'hung_turn': (hung_turn if 'hung_turn' in dir() else None),
           'last_turn_end_kind': reason, 'last_turn_end_error': err,
           'last_turn_end_at': str(ts(last_end)) if last_end else None,
           'retries_in_window': retries, 'attempts_with_zero_output': zero_usage,
           'last_assistant_msg_at': str(ts(last_assistant)) if last_assistant else None,
           'model_selection': last_model}
    # 判定
    if live_turn is not None and a.tail and (retries or zero_usage):
        verdict = f'⚠️ live turn={live_turn}，但窗口内重试 {retries} 次、{zero_usage} 次尝试 0 输出'
    elif reason == 'error':
        verdict = f'❌ 最近一轮以 error 结束：{err}'
    elif reason:
        verdict = f'✅ 最近一轮正常结束（{reason}）'
    else:
        verdict = '? 窗口内没抓到 turn/end'
    out['verdict'] = verdict
    if a.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(f"{seat}/{clone}  {sid}")
        print(f"  最近 turn={last_turn} live={live_turn}｜网关 running={gw_running}"
              + (f"｜⚠️ turn {hung_turn} 缺 turn/end（日志悬空，网关判没在跑，不是真在跑）" if 'hung_turn' in dir() else "")
              + f"｜窗口事件 {len(evs)} 条（后 {a.tail}）")
        print(f"  最近 turn/end：{reason or '无'}  {out['last_turn_end_at'] or ''}  {err or ''}")
        print(f"  窗口内 llm/retry={retries}｜0 输出尝试={zero_usage}｜最后一次 assistant 正文：{out['last_assistant_msg_at'] or '无'}")
        print(f"  当前路由：{last_model or '未记录'}")
        print(f"  判定：{verdict}")
    return 0 if (reason != 'error' and not (live_turn and retries)) else 1


if __name__ == '__main__':
    raise SystemExit(main())
