#!/usr/bin/env python3
"""DSH 会话性能分析：最近 N 个任务的耗时归因（LLM 生成 / 工具执行 / 重试 / 空闲）"""
import json, sys, time, glob, os, subprocess
from collections import Counter, defaultdict

def decompress(path):
    with open(path, 'rb') as f:
        return subprocess.run(['zstd', '-dc'], stdin=f, capture_output=True).stdout

def load(path):
    out = []
    data = decompress(path)
    for line in data.decode('utf-8', 'replace').splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if isinstance(r, dict) and 'time' in r:
            out.append(r)
    out.sort(key=lambda r: r['time'])
    return out

def analyze(path):
    evs = load(path)
    if not evs:
        return None
    hdr = None
    for line in decompress(path).decode('utf-8','replace').splitlines()[:3]:
        try:
            e = json.loads(line)
            if e.get('type') == 'session':
                hdr = e
                break
        except Exception:
            pass
    start, end = evs[0]['time'], evs[-1]['time']
    wall = (end - start) / 1000.0
    # 归因：每个事件后到下一事件的间隔 = 该事件（或其后等待）的耗时
    gap_after = Counter()          # 事件类型 -> 累计秒
    gap_max = defaultdict(float)
    for i in range(len(evs) - 1):
        dt = (evs[i+1]['time'] - evs[i]['time']) / 1000.0
        t = evs[i]['type']
        gap_after[t] += dt
        gap_max[t] = max(gap_max[t], dt)
    # 工具单次耗时：tool/call -> 其后最近一个 tool/result
    tools = []
    for i, e in enumerate(evs):
        if e.get('type') == 'tool/call':
            name = (e.get('data') or {}).get('name') or (e.get('data') or {}).get('tool') or '?'
            # 找其后最近的 tool/result
            j = i + 1
            while j < len(evs) and evs[j]['type'] != 'tool/result':
                j += 1
            if j < len(evs):
                dur = (evs[j]['time'] - e['time']) / 1000.0
                tools.append((name, dur))
    tool_sum, tool_top = Counter(), sorted(tools, key=lambda x: -x[1])[:5]
    for n, d in tools:
        tool_sum[n] += d
    retries = sum(1 for e in evs if e['type'] == 'llm/retry-started')
    return {
        'file': os.path.basename(os.path.dirname(path)),
        'origin': (hdr or {}).get('origin', '?'),
        'preset': (hdr or {}).get('agentPreset', '?'),
        'start': time.strftime('%m-%d %H:%M', time.localtime(start/1000)),
        'wall_min': wall / 60,
        'events': len(evs),
        'llm_retries': retries,
        'tool_calls': len(tools),
        'gap_llm_min': gap_after.get('step/start', 0) / 60 + gap_after.get('assistant/message', 0) / 60 + gap_after.get('turn/start', 0) / 60 + gap_after.get('llm/retry-started', 0) / 60,
        'gap_tool_min': gap_after.get('tool/call', 0) / 60,
        'after_user_min': gap_after.get('user/message', 0) / 60,
        'top_gap': [(k, v/60, gap_max[k]) for k, v in sorted(gap_after.items(), key=lambda kv: -kv[1])[:5]],
        'slow_tools': tool_top[:3],
        'tool_sum': dict(sorted(tool_sum.items(), key=lambda kv: -kv[1])[:6]),
    }

def load_head(path):
    with open(path, 'rb') as f:
        comp = zstd.ZstdDecompressor()
        reader = comp.stream_reader(f, closefd=True)
        n = 0
        while n < 3:
            line = reader.readline()
            if not line:
                break
            try:
                yield json.loads(line.decode('utf-8', 'replace'))
            except Exception:
                pass
            n += 1

def main():
    import _cli
    _cli.parse_args(prog="tools/perf-analyze.py",
                    description="DSH 会话性能分析：最近 N 个任务的耗时归因（LLM 生成 / 工具执行 / 重试 / 空闲）")
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    files = []
    base = '/home/cx/.dsh-02/sessions'
    for d in os.listdir(base):
        dp = os.path.join(base, d)
        if not os.path.isdir(dp):
            continue
        for s in os.listdir(dp):
            p = os.path.join(dp, s, 'session.v4.jsonl.zstd')
            if os.path.isfile(p):
                files.append(p)
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    files = files[:n]
    rows = []
    for p in files:
        try:
            r = analyze(p)
        except Exception as ex:
            r = {'file': os.path.basename(os.path.dirname(p)), 'error': str(ex)[:80]}
        if r:
            rows.append(r)
    print(f'{"session":<40} {"起":<12} {"墙钟min":>7} {"事件":>4} {"重试":>4} {"工具":>4}  LLM生成min  工具min  用户等min')
    print('-' * 110)
    for r in rows:
        if 'error' in r:
            print(f'{r["file"][:38]:<40}  ERROR {r["error"]}')
            continue
        print(f'{r["file"][:38]:<40} {r["start"]:<12} {r["wall_min"]:>7.1f} {r["events"]:>4} {r["llm_retries"]:>4} {r["tool_calls"]:>4}  {r["gap_llm_min"] if False else round(r["gap_llm_min"],1):>6}  {round(r["gap_tool_min"],1):>5}  {round(r["after_user_min"],1):>6}')
    print()
    print('=== 各任务最大间隔 top（事件后 -> 分钟 / 单次峰值秒） ===')
    for r in rows:
        if 'error' in r or not r.get('top_gap'):
            continue
        s = ' | '.join(f'{k} {v:.1f}m(max {m:.0f}s)' for k, v, m in r['top_gap'][:3])
        st = ' ; '.join(f'{n} {d:.1f}s' for n, d in r.get('slow_tools', []))
        print(f'  {r["file"][:24]}: {s}   慢工具: {st}')

main()
