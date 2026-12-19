#!/usr/bin/env python3
"""step0-focus-allowlist.py —— 生成 STEP0 聚焦白名单（总裁 2026-12-01 16:09 令）

总裁原话：「为了避免干扰，先把非STEP0和测试TASK之外的TASK都想办法先屏蔽掉。」

口径（★ 屏蔽 = 从调度视野移出去，台账一行不动）：
  白名单 = STEP0 相关 ∪ 测试 TASK
  其余全部列入屏蔽清单（不是删除、不是改状态、不是 archived）

判据（机判，可复算）：
  STEP0 相关： title|origin|dedup_key|ref 任一匹配 r'STEP0|STEP-0'（忽略大小写）
  测试 TASK：  ① owner_seat ∈ {chenzhengqi, chenfangse}  或
               ② title 匹配 r'测试|用例|核验|回归|复现|判据'  或
               ③ category == 'EXE'

输出：
  data/dispatch/step0-focus-allowlist.json   白名单（轮询/派单只读这张）
  data/dispatch/step0-focus-screened.json    屏蔽清单（留档，不动台账）

用法：
  python3 tools/step0-focus-allowlist.py            # 生成
  python3 tools/step0-focus-allowlist.py --check    # 只报数不写
"""
import argparse
import collections
import datetime
import json
import pathlib
import re

ROOT = pathlib.Path('/home/cx/dptest')
LEDGER = ROOT / 'data/task-registry.jsonl'
ALLOW = ROOT / 'data/dispatch/step0-focus-allowlist.json'
SCREENED = ROOT / 'data/dispatch/step0-focus-screened.json'

TERMINAL = {'closed', 'done', 'verified', 'cancelled', 'canceled',
            'rejected', 'withdrawn', 'superseded'}

STEP0_RE = re.compile(r'STEP0|STEP-0', re.I)
TEST_RE = re.compile(r'测试|用例|核验|回归|复现|判据')
TEST_SEATS = {'chenzhengqi', 'chenfangse'}


def load_truth():
    """每卡取 updated_ts 最新的那一行（★ 不是文件最后一行 —— TSK-DEL-0219 第15行 updated_ts 倒退过）"""
    rows = collections.defaultdict(list)
    with LEDGER.open(encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get('id'):
                rows[d['id']].append(d)
    last = {}
    for k, v in rows.items():
        v.sort(key=lambda d: str(d.get('updated_ts') or ''))
        last[k] = v[-1]
    return last


def classify(card):
    blob = ' '.join(str(card.get(f) or '') for f in ('title', 'origin', 'dedup_key', 'ref'))
    is_step0 = bool(STEP0_RE.search(blob))
    is_test = (card.get('owner_seat') in TEST_SEATS
               or bool(TEST_RE.search(str(card.get('title') or '')))
               or card.get('category') == 'EXE')
    return is_step0, is_test


def build():
    last = load_truth()
    live = {k: v for k, v in last.items() if v.get('status') not in TERMINAL}
    allow, screened = [], []
    for k, v in sorted(live.items()):
        s0, ts = classify(v)
        rec = {'id': k, 'status': v.get('status'), 'owner': v.get('owner_seat'),
               'category': v.get('category'), 'title': str(v.get('title') or '')[:120],
               'updated': str(v.get('updated_ts') or ''),
               'why_step0': s0, 'why_test': ts}
        (allow if (s0 or ts) else screened).append(rec)
    return {
        'generated_at': datetime.datetime.now().isoformat(timespec='seconds'),
        'source': str(LEDGER),
        'rule': {
            'step0': "title|origin|dedup_key|ref matches /STEP0|STEP-0/i",
            'test': "owner_seat in {chenzhengqi,chenfangse} OR title matches /测试|用例|核验|回归|复现|判据/ OR category==EXE",
            'screen_meaning': '从调度视野移出，台账不改不删',
            'terminal_excluded': sorted(TERMINAL),
        },
        'counts': {'live': len(live), 'allow': len(allow), 'screened': len(screened)},
        'allow': allow,
        'screened': screened,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    r = build()
    c = r['counts']
    print(json.dumps({'counts': c,
                      'step0': sum(1 for x in r['allow'] if x['why_step0']),
                      'test': sum(1 for x in r['allow'] if x['why_test']),
                      'both': sum(1 for x in r['allow'] if x['why_step0'] and x['why_test'])},
                     ensure_ascii=False))
    if a.check:
        return
    ALLOW.parent.mkdir(parents=True, exist_ok=True)
    ALLOW.write_text(json.dumps({'generated_at': r['generated_at'], 'rule': r['rule'],
                                 'counts': c, 'items': r['allow']},
                                ensure_ascii=False, indent=0), encoding='utf-8')
    SCREENED.write_text(json.dumps({'generated_at': r['generated_at'], 'rule': r['rule'],
                                    'counts': c, 'items': r['screened']},
                                   ensure_ascii=False, indent=0), encoding='utf-8')
    print('wrote', ALLOW, 'and', SCREENED)


if __name__ == '__main__':
    main()
