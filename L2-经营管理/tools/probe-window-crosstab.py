#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""窗口 2026-11-22~26：把「轮」按开头文本分类，并与「轮内是否出现 TASK 号」交叉。
修掉 probe4 的 bug：buf 每次 flush 必须清空（原来不清 ⇒ 全文累积 ⇒ 未提TASK 恒为 0）。
输出 /tmp/probe5.json（报告 §8 读它）
"""
import json, glob, subprocess, re, collections, datetime

FROM, TO = '2026-11-22', '2026-11-26'
CLS = [
    ("测试/填充", r'测试消息|填充材料|请只回复一个字|test message'),
    ("恢复记忆/读历史", r'恢复.{0,12}记忆|读取.{0,12}历史会话|读历史|压缩检查点|compact-checkpoint'),
    ("派单/交接/巡查（模板）", r'【(接手指令|割接协议|交接|派单|巡查|巡检|复核|验收)|^你是陈[\u4e00-\u9fa5]{2,3}（|【小脑】'),
    ("审批/规则注入", r'The approval policy|approval policy changed|runtime-context'),
    ("会话间投递", r'【会话间消息|【发件人|session-mail'),
]
TSK = re.compile(r'TSK-[A-Z]+-[0-9]{3,}')


def cls(t):
    for n, r in CLS:
        if re.search(r, t[:600]):
            return n
    return "其他（人类直接输入 / AG prompt）"


tok = collections.Counter(); turns = collections.Counter()
cross = collections.Counter()   # (cls, '有TASK'/'无TASK') -> tokens
cross_n = collections.Counter()
tot = 0
kinds_all = collections.Counter()

for g in glob.glob('/home/cx/.dsh-02/sessions/**/session*.jsonl.zstd', recursive=True):
    try:
        raw = subprocess.run(['zstd', '-dc', g], capture_output=True, timeout=600).stdout
    except Exception:
        continue
    buf = []
    state = {'cur': None, 'tok': 0, 'day': ''}

    def flush():
        cur = state['cur']
        if cur is None:
            return
        if FROM <= state['day'] <= TO:
            joined = "\n".join(x for _, x in buf)
            c = cls(joined)
            has = '有TASK' if TSK.search(joined) else '无TASK'
            global tot
            tot += state['tok']
            tok[c] += state['tok']; turns[c] += 1
            cross[(c, has)] += state['tok']; cross_n[(c, has)] += 1
        buf.clear()
        state['cur'] = None
        state['tok'] = 0

    for line in raw.splitlines():
        if b'/message' not in line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        t, d = o.get('type'), (o.get('data') or {})
        ts = o.get('time') or 0
        if isinstance(ts, str):
            try:
                ts = datetime.datetime.fromisoformat(ts.replace('Z', '+00:00')).timestamp() * 1000
            except Exception:
                ts = 0
        day = datetime.datetime.fromtimestamp(ts / 1000, datetime.timezone.utc).strftime('%Y-%m-%d') if ts else ''
        if t == 'user/message':
            s = d.get('source') or {}
            k = s.get('kind') or '?'
            kinds_all[k] += 1
            if k == 'user':
                k = 'user:rpc' if s.get('rpcId') else 'user:auto'
            buf.append((k, json.dumps(d, ensure_ascii=False)[:2000]))
            continue
        if t != 'assistant/message' or not (FROM <= day <= TO):
            continue
        turn = d.get('turn')
        if turn != state['cur']:
            flush()
            state['cur'] = turn
            state['day'] = day
        u = d.get('usage') or {}
        state['tok'] += int(u.get('cacheReadTokens') or 0) + int(u.get('inputTokens') or 0) + int(u.get('outputTokens') or 0)
    flush()

out = {
    "window": f"{FROM}~{TO}",
    "total_b": round(tot / 1e9, 3),
    "by_class": [[k, round(v / 1e9, 3), round(100 * v / tot, 1), turns[k]] for k, v in tok.most_common()],
    "cross": [[k, has, round(v / 1e9, 3), round(100 * v / tot, 1), cross_n[(k, has)]]
              for (k, has), v in cross.most_common()],
    "note": "轮按 data.turn 归并；分类看该轮第一条 user/message 的开头 600 字；TASK 判据=该轮全文出现 TSK-XXX-NNN",
}
json.dump(out, open('/tmp/probe5.json', 'w'), ensure_ascii=False, indent=1)
print(json.dumps(out, ensure_ascii=False, indent=1))
