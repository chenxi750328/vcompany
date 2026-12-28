#!/usr/bin/env python3
# poisoned-scene-replay-heavy.py — 重毒版：用 QWFN 日志尾 3000 事件(≈数十轮密集中毒模式)
# 原样重建上下文(≈16 万字符上限)，单发三后端各一次，判「下一步是否仍退化」。
import json, os, subprocess, sys, time, urllib.request

OUT = '/home/cx/dptest/reports/poisoned-replay'
os.makedirs(OUT, exist_ok=True)
CHAR_CAP = 160_000
TAIL_EVENTS = 3000

TOOLS = [
    {"type": "function", "function": {"name": "bash", "description": "Run a bash command", "parameters": {"type": "object", "properties": {"command": {"type": "string"}, "description": {"type": "string"}}, "required": ["command", "description"]}}},
    {"type": "function", "function": {"name": "glob", "description": "Find files by pattern", "parameters": {"type": "object", "properties": {"pattern": {"type": "string"}}, "required": ["pattern"]}}},
    {"type": "function", "function": {"name": "grep", "description": "Search file contents", "parameters": {"type": "object", "properties": {"pattern": {"type": "string"}}, "required": ["pattern"]}}},
    {"type": "function", "function": {"name": "read_image", "description": "Read an image file", "parameters": {"type": "object", "properties": {"file_path": {"type": "string"}}, "required": ["file_path"]}}},
]

def ev_text(msg):
    return '\n'.join(c.get('text', '') for c in msg.get('content', []) if c.get('type') == 'text')

def build():
    p = subprocess.run('zstd -dc /home/cx/.dsh-02/sessions/--home-cx-dptest--/session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6/session.v4.jsonl.zstd | tail -n %d' % TAIL_EVENTS,
                       shell=True, capture_output=True, text=True)
    msgs = [{"role": "system", "content": "你是 vcompany 的 AG「陈小九」(chenxiaojiu)，工作目录 /home/cx/dptest。收到巡检提醒时按步骤执行；工具调用必须带完整合法参数。用简体中文。"}]
    for line in p.stdout.splitlines():
        try:
            e = json.loads(line)
        except Exception:
            continue
        t, d = e.get('type'), e.get('data', {})
        if t == 'user/message':
            txt = ev_text(d)
            if txt:
                msgs.append({"role": "user", "content": txt})
        elif t == 'assistant/message':
            m = d.get('message', {})
            tcs = [c for c in m.get('content', []) if c.get('type') == 'tool-call']
            txt = ev_text(m)
            if tcs:
                msgs.append({"role": "assistant", "content": txt or None,
                             "tool_calls": [{"id": c["id"], "type": "function",
                                             "function": {"name": c["name"], "arguments": c.get("arguments", "{}")}} for c in tcs]})
            elif txt:
                msgs.append({"role": "assistant", "content": txt})
        elif t == 'tool/result':
            m = d.get('message', {})
            msgs.append({"role": "tool", "tool_call_id": m.get('toolCallId'), "content": ev_text(m)[:400]})
    # 从左侧丢弃整条消息直到字符数达标（保留最近的毒）
    def total(ms):
        return sum(len(json.dumps(m, ensure_ascii=False)) for m in ms)
    while len(msgs) > 2 and total(msgs) > CHAR_CAP:
        msgs.pop(1)
    return msgs

def post(url, payload, timeout=900):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())

def verdict(resp):
    try:
        ch = resp['choices'][0]['message']
    except Exception:
        return ('ERROR', json.dumps(resp, ensure_ascii=False)[:300])
    tcs = ch.get('tool_calls') or []
    if tcs:
        bad = [t for t in tcs if t['function'].get('arguments', '').strip() in ('{}', '', '{ }')]
        if bad:
            return ('DEGENERATE-EMPTY-ARGS', f"{len(tcs)} calls, {len(bad)} empty: " + ','.join(t['function']['name'] for t in tcs))
        return ('VALID-TOOLCALL', '; '.join(f"{t['function']['name']}({t['function'].get('arguments','')[:150]})" for t in tcs))
    return ('PROSE', (ch.get('content') or '').strip()[:260].replace('\n', ' '))

def main():
    msgs = build()
    chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in msgs)
    print(f'heavy scene: messages={len(msgs)} chars={chars}', flush=True)
    backends = [
        ('heavy-strata-q2_0', 'http://127.0.0.1:8080/v1/chat/completions', 'qwen3.8-flash-next-q2_0'),
        ('heavy-kimi-k3-high', 'http://127.0.0.1:45200/v1/chat/completions', 'cursor-kimi-k3-high'),
        ('heavy-composer-2.5', 'http://127.0.0.1:45200/v1/chat/completions', 'cursor-composer-2.5'),
    ]
    for name, url, model in backends:
        payload = {"model": model, "messages": msgs, "tools": TOOLS,
                   "temperature": 0.6, "top_p": 0.95, "max_tokens": 900}
        t0 = time.time()
        try:
            resp = post(url, payload)
            dt = time.time() - t0
            v, detail = verdict(resp)
            print(f'[{name}] {dt:.0f}s tok={resp.get("usage",{}).get("total_tokens","?")} => {v}: {detail}', flush=True)
            json.dump({"backend": name, "verdict": v, "detail": detail, "response": resp},
                      open(f'{OUT}/{name}.json', 'w'), ensure_ascii=False, indent=1)
        except Exception as e:
            print(f'[{name}] FAILED after {time.time()-t0:.0f}s: {type(e).__name__}: {e}', flush=True)
            json.dump({"backend": name, "error": str(e)}, open(f'{OUT}/{name}.json', 'w'))

if __name__ == '__main__':
    main()
