#!/usr/bin/env python3
# poisoned-scene-replay.py — 中毒现场同上下文换后端回放探针
# 输入: /tmp/qwfn-tail400.jsonl (QWFN session-f38ab9e2 日志尾)
# 做法: 按日志原样重建 turn 5322-5325 的消息序列(用户触发+助手工具调用+工具结果),
#       原样发给 3 个后端 × N 次, 判定下一步是否仍退化(空{}工具调用/重复中毒模式)。
# 输出: reports/poisoned-replay/<backend>-<i>.json + 汇总打印
import json, os, sys, time, urllib.request

TAIL = '/tmp/qwfn-tail400.jsonl'
OUT = '/home/cx/dptest/reports/poisoned-replay'
os.makedirs(OUT, exist_ok=True)
N = 3
TEMP = 0.6

TOOLS = [
    {"type": "function", "function": {"name": "bash", "description": "Run a bash command", "parameters": {"type": "object", "properties": {"command": {"type": "string"}, "description": {"type": "string"}}, "required": ["command", "description"]}}},
    {"type": "function", "function": {"name": "glob", "description": "Find files by pattern", "parameters": {"type": "object", "properties": {"pattern": {"type": "string"}}, "required": ["pattern"]}}},
    {"type": "function", "function": {"name": "grep", "description": "Search file contents", "parameters": {"type": "object", "properties": {"pattern": {"type": "string"}}, "required": ["pattern"]}}},
    {"type": "function", "function": {"name": "read_image", "description": "Read an image file", "parameters": {"type": "object", "properties": {"file_path": {"type": "string"}}, "required": ["file_path"]}}},
]

def ev_text(msg):
    parts = []
    for c in msg.get('content', []):
        if c.get('type') == 'text':
            parts.append(c.get('text', ''))
    return '\n'.join(parts)

def build_scene():
    events = []
    for line in open(TAIL):
        try:
            events.append(json.loads(line))
        except Exception:
            pass
    # 只取 turn 5322 起的事件(seq >= 129195)
    scene = [e for e in events if e.get('seq', 0) >= 129195]
    msgs = [{"role": "system", "content": "你是 vcompany 的 AG「陈小九」(chenxiaojiu)，工作目录 /home/cx/dptest。收到巡检提醒时按步骤执行；工具调用必须带完整合法参数。用简体中文。"}]
    for e in scene:
        t = e.get('type')
        d = e.get('data', {})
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
            msgs.append({"role": "tool", "tool_call_id": m.get('toolCallId'),
                         "content": ev_text(m)[:600]})
    return msgs

def post(url, payload, timeout=180):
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
        return ('VALID-TOOLCALL', '; '.join(f"{t['function']['name']}({t['function'].get('arguments','')[:120]})" for t in tcs))
    txt = (ch.get('content') or '').strip()
    return ('PROSE', txt[:220].replace('\n', ' '))

def main():
    msgs = build_scene()
    n_user = sum(1 for m in msgs if m['role'] == 'user')
    print(f'scene messages={len(msgs)} (user={n_user}) chars={sum(len(json.dumps(m,ensure_ascii=False)) for m in msgs)}')
    backends = [
        ('strata-q2_0-current', 'http://127.0.0.1:8080/v1/chat/completions', 'qwen3.8-flash-next-q2_0'),
        ('cursor-kimi-k3-high', 'http://127.0.0.1:45200/v1/chat/completions', 'cursor-kimi-k3-high'),
        ('cursor-composer-2.5', 'http://127.0.0.1:45200/v1/chat/completions', 'cursor-composer-2.5'),
    ]
    for name, url, model in backends:
        for i in range(N):
            payload = {"model": model, "messages": msgs, "tools": TOOLS,
                       "temperature": TEMP, "top_p": 0.95, "max_tokens": 800}
            t0 = time.time()
            try:
                resp = post(url, payload)
                dt = time.time() - t0
                v, detail = verdict(resp)
                usage = resp.get('usage', {})
                print(f'[{name} #{i}] {dt:.1f}s tok={usage.get("total_tokens","?")} => {v}: {detail}')
                json.dump({"backend": name, "i": i, "verdict": v, "detail": detail,
                           "response": resp}, open(f'{OUT}/{name}-{i}.json', 'w'), ensure_ascii=False, indent=1)
            except Exception as e:
                print(f'[{name} #{i}] FAILED: {type(e).__name__}: {e}')
                json.dump({"backend": name, "i": i, "error": str(e)},
                          open(f'{OUT}/{name}-{i}.json', 'w'), ensure_ascii=False)

if __name__ == '__main__':
    main()
