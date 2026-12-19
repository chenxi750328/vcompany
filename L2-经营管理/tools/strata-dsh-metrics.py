#!/usr/bin/env python3
"""Strata×DSH 链路度量采集（可靠性/延迟/显存）。每回合追加一行 JSONL，供 goal 与复盘使用。"""
import json, subprocess, time, pathlib, re, datetime

import _cli
_cli.parse_args(prog="tools/strata-dsh-metrics.py",
                description="Strata×DSH 链路度量采集（可靠性/延迟/显存，每回合追加一行 JSONL）")

def sh(cmd, t=8):
    try: return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t).stdout.strip()
    except Exception: return ''

out = {"ts": time.time(), "at": datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
# 引擎健康 + 上下文窗口
h = sh("curl -s -m 5 http://127.0.0.1:8080/health")
try:
    hj = json.loads(h); out["strata_ok"] = hj.get("status") == "ok"; out["max_context"] = hj.get("max_context"); out["model"] = hj.get("model")
except Exception: out["strata_ok"] = False
# 显存（可靠性关键：低于 2.5GiB 预留线就是风险区）
g = sh("/usr/lib/wsl/lib/nvidia-smi --query-gpu=memory.used,memory.free --format=csv,noheader")
m = re.match(r'\s*(\d+).*?(\d+)', g or '')
if m: out["vram_used_mib"] = int(m.group(1)); out["vram_free_mib"] = int(m.group(2))
# ollama 常驻（与 strata 争显存时会互相拖累）
ps = sh("curl -s -m 5 http://127.0.0.1:11434/api/ps")
try: out["ollama_resident"] = len((json.loads(ps) or {}).get("models") or [])
except Exception: out["ollama_resident"] = None
# 引擎日志里的吞吐/延迟（近 200 行抽 prefill/decode 与 suffix 命中）
log = "/home/cx/src/Strata/strata-q2_0.log"
tail = sh(f"tail -200 {log}") if pathlib.Path(log).exists() else ''
for pat, key in ((r'([\d.]+) tok/s', 'last_tok_s'), (r'prefill[^\n]*?([\d.]+) tok/s', 'prefill_tok_s')):
    mm = re.findall(pat, tail)
    if mm: out[key] = float(mm[-1])
# llm-gate 统计（排队/超时是延迟的直接来源）
gs = sh("curl -s -m 5 http://127.0.0.1:8099/gate/stats")
try:
    gj = json.loads(gs)
    for k in ("inflight", "queued", "total", "timeouts"):
        if k in gj: out[f"gate_{k}"] = gj[k]
except Exception: pass
# DSH 侧：近 1 小时各会话的回合结果（可靠性）
sess = pathlib.Path('/home/cx/.dsh-02/sessions')
cut = time.time() - 3600
agg = {}
for p in sess.glob('*/*/session.v4.jsonl.zstd'):
    try:
        if p.stat().st_mtime < cut: continue
        d = subprocess.run(['zstd','-dc',str(p)], capture_output=True, timeout=30).stdout.decode('utf-8','replace')
    except Exception: continue
    for ln in d.split('\n'):
        if '"turn/end"' not in ln: continue
        try: o = json.loads(ln)
        except Exception: continue
        t = o.get('time') or 0
        if t/1000 < cut: continue
        r = (o.get('data') or {}).get('reason') or {}
        k = r.get('kind') if isinstance(r, dict) else str(r)
        agg[k] = agg.get(k, 0) + 1
out["turns_1h"] = agg

# 显存构成的补充度量（仅读日志与 cmdline ✓ 零副作用）
import subprocess as _sp, re as _re
_cmd = _sp.run("ps -eo args | grep '[s]trata --serve' | head -1", shell=True, capture_output=True, text=True).stdout
for _k in ('kv-resident','max-context','conversation-cache-mib','conversation-cache-slots'):
    _m = _re.search(rf'--{_k}\s+(\S+)', _cmd or '')
    if _m: out[_k.replace('-', '_')] = _m.group(1)
_tail = _sp.run("tail -300 /home/cx/src/Strata/strata-q2_0.log", shell=True, capture_output=True, text=True).stdout or ''
_p = _re.findall(r'parked=(\d+) bytes=(\d+)', _tail)
if _p: out['parked_sessions'] = int(_p[-1][0]); out['parked_bytes'] = int(_p[-1][1])
_h = _sp.run("grep -rhoE 'STRATA_RESIDENT_HEADROOM_GIB=[0-9.]+' /etc/systemd/system/*.service /home/cx/src/Strata/*.conf 2>/dev/null | tail -1", shell=True, capture_output=True, text=True).stdout.strip()
if _h: out['headroom_policy'] = _h.split('=')[-1]
_w = _sp.run("ps -eo pid,args | grep '[s]trata-vision' | wc -l", shell=True, capture_output=True, text=True).stdout.strip()
out['vision_running'] = int(_w or 0) > 0


# 互斥动作（卸载 ollama 常驻）与 KV 流式代价，纳入同一台账 ✓
_mut = _sp.run("grep -c '卸载成功' /home/cx/dptest/reports/gpu-mutex-enforcer.log 2>/dev/null || true", shell=True, capture_output=True, text=True).stdout.strip()
out['mutex_unloads_total'] = int(_mut or 0)
_kv = _re.findall(r'KV streaming: ([\d.]+)% of \d+ block reads hit VRAM, ([\d.]+) MiB read from RAM', _tail)
if _kv: out['kv_hit_pct'] = float(_kv[-1][0]); out['kv_ram_read_mib'] = float(_kv[-1][1])


# 首 token 延迟（TTFT）与 Gate 排队 p50/p95 —— 目标②的量化基础（只读会话记录 ✓）
import glob as _g, os as _os, json as _json
_lat = []
for _p in _g.glob('/home/cx/.dsh-02/sessions/*/*/session.v4.jsonl.zstd'):
    try:
        if _os.path.getmtime(_p) < time.time() - 3600: continue
        _d = _sp.run(['zstd','-dc',_p], capture_output=True, timeout=25).stdout.decode('utf-8','replace')
    except Exception:
        continue
    _t0 = None
    for _ln in _d.split('\n'):
        if not _ln.strip(): continue
        try: _o = _json.loads(_ln)
        except Exception: continue
        _ty = _o.get('type'); _t = (_o.get('time') or 0)/1000
        if _t < time.time() - 3600: continue
        if _ty == 'request/header': _t0 = _t
        elif _ty == 'assistant/message' and _t0:
            if _t - _t0 > 0.05: _lat.append((_t - _t0) * 1000)
            _t0 = None
if _lat:
    _lat.sort()
    def _q(a, x): return round(a[min(len(a)-1, int(len(a)*x))], 1)
    out['ttft_p50_ms'] = _q(_lat, 0.5); out['ttft_p95_ms'] = _q(_lat, 0.95); out['ttft_n'] = len(_lat)

# ── 会话级故障模式（2026-10-13 总裁批准新增）：输出上限截断 / 输出退化重复 / 空转驱动 ──
#    背景：链路指标（延迟/显存/队列）全绿时，会话仍可能因"模型退化 + 自动续跑"空转 40 分钟无人知 ✓
from collections import Counter as _Ctr
_ft_cut = time.time() - 70 * 60
_maxtok = 0; _zero_tool = 0; _driven = 0; _turns_seen = 0; _rep_max = 0.0; _rep_where = ''
for _p in _g.glob('/home/cx/.dsh-02/sessions/*/*/session.v4.jsonl.zstd'):
    try:
        if _os.path.getmtime(_p) < _ft_cut: continue
        _d2 = _sp.run(['zstd', '-dc', _p], capture_output=True, timeout=25).stdout.decode('utf-8', 'replace')
    except Exception:
        continue
    _sid = _p.split('/')[-2][:22]
    _tools = None
    for _ln in _d2.split('\n'):
        if not _ln.strip(): continue
        try: _o = json.loads(_ln)
        except Exception: continue
        _t = (_o.get('time') or 0) / 1000
        if _t < _ft_cut: continue
        _ty = _o.get('type'); _dd = _o.get('data') or {}
        if _ty == 'turn/start':
            _turns_seen += 1; _tools = 0
        elif _ty == 'tool/call':
            _tools = (_tools or 0) + 1
        elif _ty == 'turn/end':
            _r = _dd.get('reason') or {}
            _k = _r.get('kind') if isinstance(_r, dict) else str(_r)
            if _k == 'max-tokens': _maxtok += 1
            if (_tools or 0) == 0 and _k == 'completed': _zero_tool += 1
            _tools = None
        elif _ty == 'user/message':
            _src = str((_dd.get('source') or {}).get('kind') or '')
            if _src in ('goal', 'schedule', 'session-mail', 'agent-message', 'subagent-settled', 'repeat-tool-reminder'):
                _driven += 1
        elif _ty == 'assistant/message':
            _m = _dd.get('message') or {}
            _txt = ''.join(str(_x.get('text') or '') for _x in (_m.get('content') or []) if isinstance(_x, dict))
            if len(_txt) >= 1500:
                _c = _Ctr(_txt[i:i + 160] for i in range(0, max(1, len(_txt) - 160), 160))
                _s, _n = _c.most_common(1)[0]
                _ratio = (_n * 160) / max(1, len(_txt))
                # 误报护栏：重复块至少出现 4 次才算退化（短消息里正常复述命令行不算）✓
                if _n >= 4 and _ratio > _rep_max:
                    _rep_max = _ratio; _rep_where = f"{_sid}:{_s[:36]!r}"
out['fault_turns_70m'] = _turns_seen
out['fault_maxtok_turns_70m'] = _maxtok
out['fault_zero_tool_turns_70m'] = _zero_tool
out['fault_driven_msgs_70m'] = _driven
out['fault_rep_max'] = round(_rep_max, 2)
if _rep_where: out['fault_rep_where'] = _rep_where
_alerts = []
if _maxtok: _alerts.append(f'输出上限截断 {_maxtok} 次')
if _zero_tool >= 5: _alerts.append(f'零工具调用回合 {_zero_tool} 次')
if _rep_max >= 0.4: _alerts.append(f'输出重复块占比 {_rep_max:.0%}')
if _driven >= 60: _alerts.append(f'自动驱动消息 {_driven} 条')
if _alerts:
    out['fault_alert'] = '; '.join(_alerts)
    try:
        with pathlib.Path('/home/cx/dptest/reports/strata-fault-alerts.log').open('a') as _fa:
            _fa.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}\t" + '; '.join(_alerts) + f"\t{_rep_where}\n")
    except Exception:
        pass

p = pathlib.Path('/home/cx/dptest/reports/strata-dsh-metrics.jsonl')
p.parent.mkdir(parents=True, exist_ok=True)
with p.open('a') as f: f.write(json.dumps(out, ensure_ascii=False) + '\n')
print(json.dumps(out, ensure_ascii=False))
