#!/usr/bin/env python3
"""sched-scope.py —— 调度范围过滤器（总裁 2026-12-01T16:24：先把非 STEP0/测试之外的 TASK 屏蔽掉）

真源：config/dispatch/sched-scope.json
用法:
  python3 tools/sched-scope.py --stats                 # 范围内/外张数（含分母，三格同报）
  python3 tools/sched-scope.py --check TSK-DEL-0589    # 单卡判定 in/out + 命中哪条规则
  python3 tools/sched-scope.py --list out --limit 10   # 列出被屏蔽的卡
判据：freeze 只影响调度，不改台账任何字段（不写 status/note）——被屏蔽卡必须可复算回来。
"""
import argparse, json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
CFG = ROOT / 'config/dispatch/sched-scope.json'
LEDGER = ROOT / 'data/task-registry.jsonl'
TERMINAL = {'closed', 'accepted', 'rejected', 'canceled', 'cancelled'}


def load_cards():
    last = {}
    for line in LEDGER.open(encoding='utf-8'):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        tid = r.get('id') or r.get('task_id')
        if tid:
            last[tid] = r
    return last


def load_cfg():
    return json.loads(CFG.read_text(encoding='utf-8'))


def decide(tid, row, cfg):
    if str(row.get('status')) in TERMINAL:
        return 'out', 'closed'
    for rule in cfg.get('include', []):
        ids = rule.get('ids') or []
        if tid in ids:
            return 'in', rule['kind']
        pat, case = rule.get('match'), rule.get('case')
        if not pat:
            continue
        blob = ' '.join(str(row.get(k) or '') for k in (rule.get('where') or []))
        if case == 'upper-substring':
            if pat.upper() in blob.upper():
                return 'in', rule['kind']
        elif case == 'regex-i':
            if re.search(pat, blob, re.I):
                return 'in', rule['kind']
    return 'out', 'scope'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stats', action='store_true')
    ap.add_argument('--check')
    ap.add_argument('--list', choices=['in', 'out'])
    ap.add_argument('--limit', type=int, default=20)
    a = ap.parse_args()
    cfg, cards = load_cfg(), load_cards()
    if a.check:
        row = cards.get(a.check)
        if not row:
            print(json.dumps({'id': a.check, 'found': False}, ensure_ascii=False))
            return 1
        side, why = decide(a.check, row, cfg)
        print(json.dumps({'id': a.check, 'status': row.get('status'), 'side': side, 'rule': why}, ensure_ascii=False))
        return 0
    buckets = {'in': [], 'out': []}
    for tid, row in cards.items():
        side, _ = decide(tid, row, cfg)
        buckets[side].append(tid)
    if a.list:
        for t in buckets[a.list][:a.limit]:
            print(t)
        return 0
    total = len(cards)
    # 固定打印三格：域 / 坏项（被屏蔽）/ 通过（范围内）
    print('域=台账卡片（去重） 分母=%d' % total)
    print('范围内(in) = %d（%.1f%%）｜被屏蔽(out) = %d（%.1f%%）' % (
        len(buckets['in']), 100.0 * len(buckets['in']) / total,
        len(buckets['out']), 100.0 * len(buckets['out']) / total))
    by = {}
    for tid in buckets['in']:
        _, why = decide(tid, cards[tid], cfg)
        by[why] = by.get(why, 0) + 1
    print('范围内构成:', json.dumps(by, ensure_ascii=False))


if __name__ == '__main__':
    sys.exit(main())
