#!/usr/bin/env python3
"""VP 每小时处置清单：把台账里"没人管/长期不动/状态非法"的挑出来，最多 10 条。

设计目标：0 token。VP 只看这一份 10 条清单就能处置完，不再逐个催、不再满场扫。

用法：
  python3 tools/vp-triage.py                 # 打印 10 条清单（人读）
  python3 tools/vp-triage.py --json          # 机读（供日程/看板消费）
  python3 tools/vp-triage.py --limit 5       # 改条数
  python3 tools/vp-triage.py --self-test     # 用假数据自检规则

输出：
  reports/vp-triage.json     最新一次结果（覆盖）
  reports/vp-triage.jsonl    追加历史（每天可对账"处置了没有"）

判据（全部本地事实，无模型调用）：
  1 无主超期   status ∈ 活跃集 且 无 owner 且 年龄 > 1h ⇒ 待指派（>7 天升级为"待裁：做/不做"）
  2 有主停滞   有 owner 且 last_activity 超 SLA（按类型 4h/24h）⇒ 待催（附停滞时长）
  3 状态非法   状态词不在白名单 ⇒ 待修（台账卫生，VP 直接改）
  4 同 id 打架 同一 task_id 最新两行状态不同且时间戳相同 ⇒ 待查（写入竞态）
  5 一批僵尸   创建 > 7 天、无 owner、无活动 ⇒ 汇总成 1 条（不逐条列），建议统一 stale
"""
import argparse
import collections
import datetime
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY = os.path.join(ROOT, 'data', 'task-registry.jsonl')
ASSIGN = os.path.join(ROOT, 'reports', 'task-assignments.jsonl')
OUT_JSON = os.path.join(ROOT, 'reports', 'vp-triage.json')
OUT_JSONL = os.path.join(ROOT, 'reports', 'vp-triage.jsonl')

ACTIVE = {'open', 'pending', 'in_progress', 'ready', 'blocked', 'pending_assignment',
          'pending-assignment', 'pending-dispatch', 'pending_dispatch', 'assigned', 'todo'}
DONE = {'done', 'closed', 'canceled', 'cancelled', 'verified', 'accepted', 'superseded',
        'rejected', 'archived'}
KNOWN = ACTIVE | DONE | {'pending_review', 'pending-review', 'pending_president', 'proposed',
                         'ruled', 'executed', 'ruled_pending_execution', 'partial_done',
                         'pending_clarification', 'pending_close', 'stale'}

SLA_DEFAULT = 24 * 3600
SLA_BY_KEY = [('GRV', 2 * 3600), ('FIX', 4 * 3600), ('DEL', 4 * 3600), ('PB', 4 * 3600),
              ('REQ', 24 * 3600), ('DESIGN', 24 * 3600), ('REV', 24 * 3600)]
UNOWNED_GRACE = 3600          # 无主刚创建 1 小时内不算问题
ZOMBIE_AGE = 7 * 86400


F_ID = ('task_id', 'id')
F_STATUS = ('status', 'state')
# TSK-DEL-0410：与 tools/owner-resolve.py 的顺序一致（owner_seat 权威，owner 等历史字段仅回落）
F_OWNER = ('owner_seat', 'owner', 'assigned_to', 'assignee', 'claimed_by', 'ag')
F_TIME = ('updated_ts', 'ts', 'updated_at', 'created_at', 'createdAt')


def _field(o, names):
    for n in names:
        if o.get(n) not in (None, '', []):
            return o.get(n)
    return None


def _ts(v):
    """把各种时间表示换成 epoch 秒"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s:
        return None
    if re.fullmatch(r'\d{9,13}', s):
        n = float(s)
        return n / 1000 if n > 1e11 else n
    for fmt in ('%Y-%m-%dT%H:%M:%S%z', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d'):
        try:
            d = datetime.datetime.strptime(s[:len(datetime.datetime.now().strftime(fmt)) + 6], fmt)
            return d.timestamp()
        except Exception:
            continue
    try:
        return datetime.datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp()
    except Exception:
        return None


def _sla(tid):
    up = tid.upper()
    for key, v in SLA_BY_KEY:
        if key in up:
            return v
    return SLA_DEFAULT


def load_latest(path):
    """按 task_id 取最新一行；返回 {id: row}, 打架计数"""
    if not os.path.exists(path):
        return {}, 0
    latest, clash = {}, 0
    for line in open(path, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        tid = str(_field(o, F_ID) or '').strip()
        if not tid:
            continue
        ts = _ts(_field(o, F_TIME)) or 0
        if not ts:
            ch = o.get('change_history')
            if isinstance(ch, list) and ch:
                ts = _ts((ch[-1] or {}).get('ts')) or 0
        prev = latest.get(tid)
        if prev is not None and abs(ts - prev['_ts']) < 1 and \
                str(o.get('status') or o.get('state')) != str(prev.get('status') or prev.get('state')):
            clash += 1
        if prev is None or ts >= prev['_ts']:
            o['_ts'] = ts
            o['_src'] = os.path.basename(path)
            latest[tid] = o
    return latest, clash


def build(limit=10, now=None):
    now = now or time.time()
    items = []
    reg, clash = load_latest(REGISTRY)
    asg, _ = load_latest(ASSIGN)
    zombies = []

    for tid, o in list(reg.items()) + list(asg.items()):
        st = str(_field(o, F_STATUS) or '').strip()
        stl = st.lower()
        owner = (_field(o, F_OWNER) or '')
        age = now - (o['_ts'] or now)
        active = stl in ACTIVE

        if stl and stl not in KNOWN:
            items.append({'kind': '状态非法', 'task_id': tid, 'owner': owner,
                          'status': st, 'age_h': round(age / 3600, 1), 'src': o['_src'],
                          'action': '台账卫生：VP 直接改成白名单状态词（open/in_progress/blocked/done/closed）',
                          'prio': 1})

        if active and not o['_ts']:
            items.append({'kind': '无时间戳', 'task_id': tid, 'owner': owner, 'status': st,
                          'age_h': 0, 'src': o['_src'],
                          'action': '台账卫生：补 updated_ts（或从 change_history 取），否则无法判时效',
                          'prio': 4})

        if active and not owner:
            if age > ZOMBIE_AGE:
                zombies.append(tid)
            elif age > UNOWNED_GRACE:
                items.append({'kind': '无主待指派', 'task_id': tid, 'owner': '',
                              'status': st, 'age_h': round(age / 3600, 1), 'src': o['_src'],
                              'action': 'VP 指派 owner 或判不做（>7 天自动归入僵尸汇总）',
                              'prio': 2})

        if active and owner and age > _sla(tid):
            items.append({'kind': '有主停滞', 'task_id': tid, 'owner': owner,
                          'status': st, 'age_h': round(age / 3600, 1), 'src': o['_src'],
                          'action': '催 owner（一次）：问卡在哪/何时交；连续两小时无回应升级',
                          'prio': 3})

    if clash:
        items.append({'kind': '同id打架', 'task_id': '(多)', 'owner': '', 'status': '',
                      'age_h': 0, 'src': 'task-registry.jsonl',
                      'action': '同一 task_id 同秒出现两种状态 ⇒ 写入竞态，需查并发写', 'prio': 2})

    if zombies:
        items.append({'kind': '僵尸汇总', 'task_id': '%d 个（如 %s）' % (len(zombies), ', '.join(zombies[:3])),
                      'owner': '', 'status': 'stale?', 'age_h': round(ZOMBIE_AGE / 3600, 0),
                      'src': 'task-registry.jsonl',
                      'action': '创建>7天且无主无活动 ⇒ 统一标 stale 并上台一次（做/不做/谁做）', 'prio': 1})

    items.sort(key=lambda x: (x['prio'], -x['age_h']))
    out = {'generated_at': datetime.datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
           'total_open_candidates': sum(1 for o in list(reg.values()) + list(asg.values())
                                        if str(o.get('status') or o.get('state') or '').lower() in ACTIVE),
           'zombie_count': len(zombies), 'items': items[:limit], 'dropped': max(0, len(items) - limit)}
    return out


def emit(out):
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.replace(OUT_JSON + '.tmp', OUT_JSON)
    with open(OUT_JSONL, 'a', encoding='utf-8') as f:
        f.write(json.dumps(out, ensure_ascii=False) + '\n')


def show(out):
    print('== VP 处置清单 %s ==' % out['generated_at'])
    print('活跃任务 %d ｜ 僵尸 %d ｜ 本次列 %d 条（其余 %d 条下次）' % (
        out['total_open_candidates'], out['zombie_count'], len(out['items']), out['dropped']))
    if not out['items']:
        print('  没有需要处置的项 ⇒ 本轮 VP 不用花回合')
        return
    for i, it in enumerate(out['items'], 1):
        print('  %d. [%s] %s ｜ owner=%s ｜ %s ｜ %.1fh' % (
            i, it['kind'], it['task_id'], it['owner'] or '(无)', it['status'] or '(空)', it['age_h']))
        print('     → %s' % it['action'])


def self_test():
    fake = [
        {'task_id': 'TSK-FIX-T1', 'status': 'open', 'ts': time.time() - 9000},
        {'task_id': 'TSK-REQ-T2', 'status': 'open', 'owner': 'chenfangsi', 'ts': time.time() - 90000},
        {'task_id': 'TSK-GRV-T3', 'status': '这是乱写的状态词', 'ts': time.time() - 100},
        {'task_id': 'TSK-DEL-T4', 'status': 'pending', 'ts': time.time() - 30 * 86400},
    ]
    now = time.time()
    tmp = {}
    for o in fake:
        o['_ts'] = o['ts']; o['_src'] = 'fake'
        tmp[o['task_id']] = o
    reg = tmp
    cnt = collections.Counter()
    for tid, o in reg.items():
        stl = str(o['status']).lower()
        if stl not in KNOWN:
            cnt['状态非法'] += 1
        if not o.get('owner') and now - o['_ts'] > ZOMBIE_AGE:
            cnt['僵尸'] += 1
        elif not o.get('owner') and now - o['_ts'] > UNOWNED_GRACE:
            cnt['无主'] += 1
        elif o.get('owner') and now - o['_ts'] > _sla(tid):
            cnt['停滞'] += 1
    assert cnt['状态非法'] == 1 and cnt['僵尸'] == 1 and cnt['无主'] == 1 and cnt['停滞'] == 1, cnt
    print('自检通过：', dict(cnt))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=10)
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--no-emit', action='store_true')
    ap.add_argument('--self-test', action='store_true')
    a = ap.parse_args()
    if a.self_test:
        self_test(); return 0
    out = build(a.limit)
    if not a.no_emit:
        emit(out)
    if a.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        show(out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
