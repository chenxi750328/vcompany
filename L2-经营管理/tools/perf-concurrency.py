#!/usr/bin/env python3
"""4 会话 LLM 生成窗口叠加：并发度 + 单请求时长（成功 attempt 的耗时）"""
import json, os, subprocess
from collections import defaultdict
import _cli

_cli.parse_args(prog="tools/perf-concurrency.py",
                description="4 会话 LLM 并发 + 单请求时长分析（扫全部会话日志，慢）")

SH = '/home/cx/.dsh-02/sessions'

def decompress(path):
    with open(path, 'rb') as f:
        return subprocess.run(['zstd', '-dc'], stdin=f, capture_output=True).stdout

def load(path):
    out = []
    for line in decompress(path).decode('utf-8', 'replace').splitlines():
        line = line.strip()
        if not line: continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if isinstance(r, dict) and 'time' in r:
            out.append(r)
    out.sort(key=lambda r: r['time'])
    return out

# 找到 10-03 17:16 的三个子代理 + lead 会话
files = {}
names = {}
for d in os.listdir(SH):
    dp = os.path.join(SH, d)
    if not os.path.isdir(dp): continue
    for s in os.listdir(dp):
        for fn in ('session.v4.jsonl', 'session.v4.jsonl.zstd'):
            p = os.path.join(dp, s, fn)
            if os.path.isfile(p):
                try:
                    evs = load(p)
                except Exception:
                    continue
                if not evs: continue
                hdr = next((e for e in evs if e.get('type') == 'session'), None)
                import time as _t
                start = evs[0]['time']/1000
                st = _t.strftime('%m-%d %H:%M', _t.localtime(start))
                names[s] = (st, (hdr or {}).get('agentPreset','?')[:20], (hdr or {}).get('origin','?'))
                files[s] = evs
# 只留 10-03 启动的
sel = {k:(v,n) for k,(v,n) in ((k,(files[k],names[k])) for k in files) if names[k][0].startswith('10-03')}
print("选中会话:")
for k,(evs,n) in sel.items():
    print(f"  {k[:12]} 起{n[0]} preset={n[1]} origin={n[2]} events={len(evs)}")

# 事件时间轴
all_events = []
for k, (evs, n) in sel.items():
    for e in evs:
        all_events.append((e['time'], k, e))
all_events.sort(key=lambda x: x[0])

# LLM 生成窗口：从 step/start（或 llm/retry-started 成功前）到其后第一个 tool/call / assistant/message
# 更稳的口径：每个 llm attempt 的窗口 = [step/start 或 retry-started, 其后紧跟的 tool/call/assistant/message]
windows = []  # (t0, t1, sess, label)
for k, (evs, n) in sel.items():
    for i, e in enumerate(evs):
        t0 = e['time']
        if e['type'] == 'step/start':
            # 找其后第一个 tool/call 或 assistant/message（跨过 retry 事件）
            j = i+1
            while j < len(evs) and evs[j]['type'] not in ('tool/call','assistant/message','llm/retry'):
                j += 1
            if j < len(evs):
                windows.append((t0, evs[j]['time'], k[:8], 'step'))
                break  # step/start 之后到第一次落地的总时长（含重试）
# 单 attempt 时长：llm/retry-started 或 step/start 后的 attempt 到落地（只看最后一个 attempt = 成功那次）
singles = []
for k, (evs, n) in sel.items():
    for i, e in enumerate(evs):
        if e['type'] == 'llm/retry':  # 该次 attempt 失败的时间点
            pass
        if e['type'] in ('step/start','llm/retry-started'):
            j = i+1
            while j < len(evs) and evs[j]['type'] not in ('tool/call','assistant/message','llm/retry'):
                j += 1
            if j < len(evs) and evs[j]['type'] in ('tool/call','assistant/message'):
                dur = (evs[j]['time']-e['time'])/1000
                singles.append((dur, k[:8], e['type']))
singles.sort(key=lambda x: -x[0])
print(f"\n=== 成功 attempt 时长 top-15（单次请求：发起到首块落地，含排队+生成） ===")
for dur, k, t in singles[:15]:
    print(f"  {dur:7.0f}s  {k}  (after {t})")
import statistics
vals = [d for d,_,_ in singles]
if vals:
    print(f"  n={len(vals)} 中位={statistics.median(vals):.0f}s 均值={statistics.mean(vals):.0f}s P90={sorted(vals)[int(len(vals)*0.9)]:.0f}s 最大={max(vals):.0f}s")

# 重叠并发度：把每个会话的 [最早step,start 到 最晚事件] 切分
# 简化：1 秒粒度，统计每个时刻有几个会话"在窗口内"（用 attempt 区间）
intervals = []
for k, (evs, n) in sel.items():
    for i, e in enumerate(evs):
        if e['type'] in ('step/start','llm/retry-started'):
            j = i+1
            while j < len(evs) and evs[j]['type'] not in ('tool/call','assistant/message','llm/retry'):
                j += 1
            if j < len(evs):
                intervals.append((e['time']/1000, evs[j]['time']/1000, k[:8]))
# 峰值并发
import time as _t
events2 = []
for a,b,k in intervals:
    events2.append((a,1)); events2.append((b,-1))
events2.sort()
peak = cur = 0; peak_t=None
for t,d in events2:
    cur += d
    if cur > peak:
        peak = cur; peak_t = t
print(f"\n=== 峰值并发（同一时刻 in-flight attempt 数）= {peak}  时刻 {_t.strftime('%H:%M:%S', _t.localtime(peak_t)) if peak_t else '?'} ===")
# 逐小时并发画像
from collections import Counter
by_min = Counter()
for a,b,k in intervals:
    m = _t.localtime(a).tm_hour*60 + _t.localtime(a).tm_min
    by_min[m//10*10] += 1
print("  (每 10min 桶的 attempt 数：", dict(sorted(by_min.items())), ")")

# 重试明细
print("\n=== 各会话 llm/retry 明细（turn/step/attempt 耗时）===")
for k, (evs, n) in sel.items():
    rs = [e for e in evs if e['type']=='llm/retry']
    if not rs: continue
    first_ts = min(intervals, key=lambda x:x[0])[0] if intervals else None
    print(f"  {k[:12]} 重试 x{len(rs)}: " + " | ".join(f"t{r['data'].get('turn')}s{r['data'].get('step')} #r{r['data'].get('retry')}" for r in rs[:12]))
