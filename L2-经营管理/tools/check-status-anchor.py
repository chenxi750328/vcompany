#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按「主体 + 值」二元组核对信件里的状态声明（不按行）。

用途：解决「一行里多个主体 ⇒ 行级 grep 把 A 的错记到 B 头上」。
判据：状态必须在**同一子句内**与主体相邻；子句分隔符 = ｜ | ；； ← -> （含全角）
用法：
  check-status-anchor.py --task TSK-DEL-0558 [--from 2026-11-26T09:00] [--to ...] [--who chenfangxian]
输出：时刻 chat_id 主体 值 ；--expect 1/2 只列不符者
"""
import json, re, sys, argparse, os

CL = '/home/cx/dptest/data/dispatch/chats.jsonl'
SEP = re.compile(r'[｜|;；]|←|->|→')
ID = re.compile(r'(TSK-[A-Z]+-\d+)')
VAL = re.compile(r'\b(\d+/\d+)\b')

def clauses(text):
    for line in text.splitlines():
        for c in SEP.split(line):
            yield c.strip()

def rows():
    last = {}
    for l in open(CL, encoding='utf-8', errors='replace'):
        l = l.strip()
        if not l:
            continue
        try:
            r = json.loads(l)
        except Exception:
            continue
        last[r.get('chat_id')] = r
    return last

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--task', required=True)
    ap.add_argument('--from', dest='frm')
    ap.add_argument('--to', dest='to')
    ap.add_argument('--who')
    ap.add_argument('--expect')
    a = ap.parse_args()
    out = []
    for cid, r in rows().items():
        s = str(r.get('sent_at') or '')
        if not s.startswith('2026-11-26'):
            continue
        if a.frm and s < a.frm:
            continue
        if a.to and s > a.to:
            continue
        if a.who and r.get('from') != a.who:
            continue
        for c in clauses(str(r.get('text') or '')):
            ids = ID.findall(c)
            if a.task not in ids:
                continue
            # 子句里出现别的任务 id ⇒ 该值可能属于别人，跳过（宁漏勿错）
            if len(ids) > 1:
                continue
            m = VAL.search(c)
            if m:
                out.append((s, cid, m.group(1), c[:70]))
    out.sort()
    bad = [o for o in out if a.expect and o[2] != a.expect]
    for s, cid, v, c in (bad if a.expect else out):
        print(f'{s}  {cid}  {v}  | {c}')
    print(f'--- 命中 {len(out)} 条；不等 {a.expect} 的 {len(bad)} 条' if a.expect else f'--- 命中 {len(out)} 条')

if __name__ == '__main__':
    sys.exit(main())
