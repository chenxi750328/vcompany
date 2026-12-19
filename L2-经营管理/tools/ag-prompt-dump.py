#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ag-prompt-dump.py —— 把每个 AG **真正收到的 system prompt** 从会话日志里原样掏出来。

为什么在 session log 里：DSH 把每轮发给模型的 system message 作为 `system/message` 事件写进
transcript（实测：我的会话里有 11 条，每条 ~13KB，正文就是【身份】【L2 分身】【L1 身份】
【L2 岗位基线】【通用规则 · 真源 config/rules/ag-rules.md】…）。
所以这不是"从日志推断"，而是**日志里存的就是发出去的那段 prompt 原文**。

输出：reports/ag-prompt-real/<席位>.<分身>.txt（原文）+ reports/ag-prompt-real.json（索引）
用法：
  python3 tools/ag-prompt-dump.py                # 全部登记 AG
  python3 tools/ag-prompt-dump.py --ag chenzhengqi --show   # 表格 + 打印该席原文
"""
import argparse, json, os, re, subprocess, sys

BASE = '/home/cx/dptest'
SESS_ROOT = '/home/cx/.dsh-02/sessions/--home-cx-dptest--'
OUT_DIR = f'{BASE}/reports/ag-prompt-real'
# 兼容两种格式：旧 `- **R-xxx**（…`  新 `- R-xxx〔必须〕…`
RID = re.compile(r'-\s*\**(R-(?:LEGACY-\d{3}|\d{3,8})|GOV-[A-Z0-9-]+)\**\s*[（(〔：:]')


def last_system_message(path):
    """流式扫一遍：只保留**最后一条完整 instructions**（含【L1 身份】或【通用规则】段），
    以及最后一条 system/message（可能只是提醒，不代表完整 prompt）。"""
    p = subprocess.Popen(['zstd', '-dc', path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    last, last_full, n, n_full = None, None, 0, 0
    for raw in p.stdout:
        if b'"system/message"' not in raw:
            continue
        try:
            ev = json.loads(raw)
        except Exception:
            continue
        if ev.get('type') != 'system/message':
            continue
        d = ev.get('data') or {}
        msg = d.get('message') or {}
        txt = ''
        for part in (msg.get('content') or []):
            if isinstance(part, dict) and part.get('type') == 'text':
                txt += part.get('text') or ''
        if txt.strip():
            rec = {'turn': d.get('turn'), 'step': d.get('step'), 'time': ev.get('time'), 'text': txt}
            last = rec
            n += 1
            # 完整 instructions 才带身份/规则段；只有提醒的 system message 不能当"这个 AG 的 prompt"
            if '【L1 身份' in txt or '【通用规则' in txt or '通用规则 · 真源' in txt:
                last_full = rec
                n_full += 1
    p.stdout.close(); p.wait()
    return (last_full or last), n, n_full


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ag', default='')
    ap.add_argument('--show', action='store_true')
    a = ap.parse_args()
    clones = json.load(open(f'{BASE}/config/agnet/clones.json', encoding='utf-8')).get('clones') or []
    os.makedirs(OUT_DIR, exist_ok=True)
    rows, seen = [], set()
    for c in clones:
        sid, seat = c.get('sid_current'), c.get('seat')
        if not sid or sid in seen or (a.ag and a.ag != seat):
            continue
        seen.add(sid)
        path = os.path.join(SESS_ROOT, f"session-{sid.replace('session-', '')}", 'session.v4.jsonl.zstd')
        rec = {'seat': seat, 'clone': c.get('clone_id'), 'sid': sid}
        if not os.path.exists(path):
            rec['state'] = 'no_session_file'; rows.append(rec); continue
        sm, n, n_full = last_system_message(path)
        if not sm:
            rec['state'] = 'no_system_message'; rows.append(rec); continue
        txt = sm['text']
        ids = sorted(set(RID.findall(txt)))
        rec.update({'state': 'ok', 'turn': sm['turn'], 'msgs': n, 'full_msgs': n_full, 'chars': len(txt),
                    'rule_ids': ids, 'rule_count': len(ids),
                    'has_registry_block': '注册表已批准规则' in txt,
                    'file': os.path.join(OUT_DIR, f"{seat}.{c.get('clone_id')}.txt")})
        with open(rec['file'], 'w', encoding='utf-8') as f:
            f.write(f"# {seat} / {c.get('clone_id')} / {sid}｜最后一份完整 instructions: turn={sm['turn']}（共 {n} 条 system/message，其中完整 {n_full} 条）\n"
                    f"# 这是从会话日志里取出的**最后一条** system message 原文（即发给模型的 prompt）\n\n{txt}\n")
        rows.append(rec)
    json.dump({'generated_at': __import__('datetime').datetime.now().astimezone().isoformat(timespec='seconds'), 'rows': rows},
              open(f'{BASE}/reports/ag-prompt-real.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    ok = [r for r in rows if r['state'] == 'ok']
    print(f"{'席位':<14}{'分身':<12}{'状态':<14}{'prompt字数':>9}{'规则条数':>7}{'规则段':>6}")
    for r in rows:
        if r['state'] == 'ok':
            print(f"{r['seat']:<14}{str(r['clone']):<12}{'实证':<14}{r['chars']:>9}{r['rule_count']:>7}{'有' if r['has_registry_block'] else '无':>6}")
        else:
            print(f"{r['seat']:<14}{str(r['clone']):<12}{r['state']:<14}{'-':>9}{'-':>7}{'-':>6}")
    print(f"\n实证 {len(ok)}/{len(rows)}；原文落 {OUT_DIR}/")
    if a.show:
        for r in ok:
            if a.ag and r['seat'] != a.ag:
                continue
            t = open(r['file'], encoding='utf-8').read()
            i = t.find('注册表已批准规则')
            print('=' * 70)
            print(t[:400])
            print('……')
            print(t[i - 120:i + 2200] if i > 0 else '（该 AG 的 prompt 里没有规则段）')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
