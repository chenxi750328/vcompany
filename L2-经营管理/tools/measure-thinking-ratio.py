#!/usr/bin/env python3
"""量「真实业务里思考 token 占输出的比例」。
口径：DSH 会话日志里的 assistant/message.content 块 —— reasoning（思考）vs text（正文）。
token 估算与代理硬闸同口径（CJK/1.0 + 其他/4），只用于比值，不用于计费。
用法：--days 7 [--max-mb 400]
"""
import argparse, glob, json, os, subprocess, sys, time, collections

def est(text):
    if not text: return 0
    cjk = 0
    for ch in text:
        o = ord(ch)
        if 0x4E00 <= o <= 0x9FFF or 0x3000 <= o <= 0x303F or 0xFF00 <= o <= 0xFFEF:
            cjk += 1
    return int(cjk / 1.0 + (len(text) - cjk) / 4) + 1

ap = argparse.ArgumentParser()
ap.add_argument('--days', type=float, default=7)
ap.add_argument('--max-mb', type=float, default=400)
a = ap.parse_args()
cut = time.time() - a.days * 86400
tot_r = tot_t = 0
per_turn = []
sessions = []
files = glob.glob(os.path.expanduser('~/.dsh-02/sessions/*/session-*/session.v4.jsonl.zstd'))
files = [f for f in files if os.path.getmtime(f) >= cut and os.path.getsize(f) <= a.max_mb * 2**20]
print(f"扫 {len(files)} 个会话日志（近 {a.days} 天，单个 ≤{a.max_mb}MB）")
for f in files:
    try:
        raw = subprocess.run(['zstd', '-dc', f], capture_output=True, timeout=300).stdout
    except Exception:
        continue
    sr = st_ = 0
    n_turns = 0
    for line in raw.split(b'\n'):
        if b'"assistant/message"' not in line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        msg = (d.get('data') or {}).get('message') or {}
        r = t = 0
        for blk in msg.get('content') or []:
            if not isinstance(blk, dict): continue
            ty = blk.get('type')
            if ty == 'reasoning':
                r += est(blk.get('text') or '')
            elif ty == 'text':
                t += est(blk.get('text') or '')
        if r or t:
            sr += r; st_ += t; n_turns += 1
            per_turn.append((r, t))
    if sr or st_:
        sessions.append((os.path.basename(os.path.dirname(f)), sr, st_, n_turns))
        tot_r += sr; tot_t += st_
print(f"\n总思考 {tot_r:,} tok ／ 总正文 {tot_t:,} tok  （{len(per_turn):,} 条助手消息）")
if tot_t:
    print(f"思考/正文 = {tot_r/tot_t:.2f}  思考占输出 = {tot_r/(tot_r+tot_t)*100:.1f}%")
    print(f"⇒ 等效输出放大 = {(tot_r+tot_t)/tot_t:.2f}×")
m = [r/(r+t) for r, t in per_turn if r + t > 50]
if m:
    m.sort()
    print(f"\n按消息看思考占比：p50={m[len(m)//2]*100:.0f}%  p90={m[int(.9*len(m))]*100:.0f}%")
sessions.sort(key=lambda x: -(x[1] + x[2]))
print("\n正文最多的 5 个会话：")
for sid, r, t, n in sessions[:5]:
    print(f"  {sid[:22]}… 正文 {t:>8,} 思考 {r:>8,} 占比 {r/(r+t)*100:4.0f}%  消息 {n}")
