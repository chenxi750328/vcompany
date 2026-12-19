#!/usr/bin/env python3
"""run-writeback.py —— RUN 终态 → 台账事件 的「最后一公里」写手（CTO 复盘断点①）

问题（2026-12-01 复盘）：run 层只管"这次执行跑完没"，台账层只管"交付物+第二席核验"，
中间**没有任何组件把前者变成后者** ⇒ 执行完了卡还是 open，只能人手工 task-update。

本工具的边界（不越红线）：
  · 调度器**不替执行席写台账**（否则就是派单方自证，§15 红线）
  · 它只做三件事：识别终态 run → 落一条 run 事件（append-only）→ 打印**该由谁、用哪条命令**去回写
  · 幂等：同一 run_id 只落一次（事件文件里有即跳过）

用法:
  python3 tools/run-writeback.py --dry          # 只统计缺口（默认）
  python3 tools/run-writeback.py --apply        # 落事件到 data/dispatch/run-events.jsonl
  python3 tools/run-writeback.py --assert-cover # 判据：终态 run 的"无事件"数必须为 0，否则 rc=1
退出码: 0 正常 / 1 覆盖缺口 / 2 输入缺失
"""
import argparse, json, pathlib, sys, datetime

BASE = pathlib.Path(__file__).resolve().parent.parent
RUNS = BASE / 'data' / 'dispatch' / 'runs.jsonl'
EVENTS = BASE / 'data' / 'dispatch' / 'run-events.jsonl'
TERMINAL = {'completed', 'failed', 'timeout', 'cannot_start'}


def latest_runs():
    last = {}
    if not RUNS.exists():
        return last
    for line in RUNS.open(encoding='utf-8'):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        rid = r.get('run_id')
        if rid:
            last[rid] = r          # append-only：同 id 最后一行是真值
    return last


def done_ids():
    ids = set()
    if EVENTS.exists():
        for line in EVENTS.open(encoding='utf-8'):
            try:
                ids.add(json.loads(line).get('run_id'))
            except Exception:
                pass
    return ids


def writeback_command(r):
    """给执行席的复算命令（含 run 证据与任务号），不是替他写。"""
    return ("python3 tools/task-update.py --id %s --note \"run=%s state=%s exit=%s result=%s\" "
            "--verified-by <第二席，不得是本席>" % (
                r.get('task'), r.get('run_id'), r.get('state'), r.get('exit_code'), r.get('result_path')))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--assert-cover', action='store_true')
    a = ap.parse_args()
    runs = latest_runs()
    if not runs:
        print(json.dumps({'ok': False, 'error': 'runs.jsonl 缺失或为空'}, ensure_ascii=False))
        return 2
    term = {rid: r for rid, r in runs.items() if r.get('state') in TERMINAL and r.get('task')}
    have = done_ids()
    gap = {rid: r for rid, r in term.items() if rid not in have}
    print(json.dumps({'total_runs': len(runs), 'terminal_with_task': len(term),
                      'events': len(have), 'gap': len(gap),
                      'by_state': {s: sum(1 for r in term.values() if r.get('state') == s)
                                   for s in sorted(TERMINAL)}}, ensure_ascii=False))
    if a.assert_cover:
        if gap:
            print(json.dumps({'ok': False, 'code': 'RUN_WRITEBACK_GAP',
                              'sample': [{'run_id': k, 'task': v.get('task'), 'state': v.get('state')}
                                         for k, v in list(gap.items())[:3]]}, ensure_ascii=False))
            return 1
        print(json.dumps({'ok': True, 'code': 'RUN_WRITEBACK_COVERED'}, ensure_ascii=False))
        return 0
    if a.apply and gap:
        EVENTS.parent.mkdir(parents=True, exist_ok=True)
        now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec='seconds')
        with EVENTS.open('a', encoding='utf-8') as f:
            for rid, r in gap.items():
                f.write(json.dumps({
                    'ts': now, 'kind': 'run_terminal', 'run_id': rid, 'task': r.get('task'),
                    'seat': r.get('seat'), 'ag': r.get('ag'), 'state': r.get('state'),
                    'exit_code': r.get('exit_code'), 'result_path': r.get('result_path'),
                    'started_at': r.get('started_at'), 'ended_at': r.get('ended_at'),
                    'writer': 'dispatcher(tools/run-writeback.py)',
                    'next_action_owner': r.get('seat') or r.get('ag'),
                    'next_action_cmd': writeback_command(r),
                }, ensure_ascii=False) + '\n')
        print(json.dumps({'ok': True, 'wrote': len(gap), 'file': str(EVENTS)}, ensure_ascii=False))
    for rid, r in list(gap.items())[:5]:
        print('  GAP %s task=%s state=%s seat=%s' % (rid, r.get('task'), r.get('state'), r.get('seat')))
    return 0


if __name__ == '__main__':
    sys.exit(main())
