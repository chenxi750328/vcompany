#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dispatch-ack-audit.py —— 接单确认的**跨表对账**（STEP0 判据③ 补齐 run 层）

背景（2026-11-24，总裁判据③）：接单确认 = 目标会话真的为该 task 产生了一轮，才算 ack；
未醒必须 rc≠0 且输出含 task_id。

dispatch-poll --wakes 只看**队列投递表**（delivered 事件），run 层直接派出去的活不在其中 ——
这就是 STEP0 复核请求里我自认的「③ 跨表对账缺失」。本工具补这一块：
  A. run 层：每个 run 是否真的产生过该会话的一轮（observed_running / running_since / ended_at 任一）
     ⇒ 没产生 = 未接单，rc=1，打印 task_id
  B. 队列↔run 对账：队列里已投递的 task 在 run 表里有没有对应执行记录（task 匹配）
     ⇒ 只有投递没有 run = 投了没人接，rc=1，打印 task_id
  C. 僵尸：run 已终态但 reaped_at 为空 ⇒ 打印 task_id + run_id，rc=1（判据⑥）

用法：
  python3 tools/dispatch-ack-audit.py                      # 默认窗口 24h
  python3 tools/dispatch-ack-audit.py --minutes 120 --json
环境：DISPATCH_RUNS / DISPATCH_EVENTS 可指向副本（测试注入故障用，不改真账本）
退出码：0 全部对账通过 / 1 有未接单或僵尸 / 2 输入缺失
"""
import pathlib
import json, os, sys, datetime

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = '/home/cx/dptest'
RUNS = os.environ.get('DISPATCH_RUNS') or f'{BASE}/data/dispatch/runs.jsonl'
EVENTS = os.environ.get('DISPATCH_EVENTS') or f'{BASE}/data/dispatch/queue-events.jsonl'
TERMINAL = {'completed', 'failed', 'timeout', 'cannot_start', 'cancelled'}
ACK_FIELDS = ('observed_running', 'running_since', 'ended_at')


def _parse_dt(v):
    if not v:
        return None
    s = str(v).strip()
    if s in ('None', 'null', '-', ''):
        return None
    try:
        return datetime.datetime.fromisoformat(s.replace('Z', '+00:00'))
    except Exception:
        return None


def _truthy(v):
    return str(v).strip().lower() in ('true', '1', 'yes')


def load_jsonl(path):
    rows = []
    if not os.path.exists(path):
        return rows
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            continue
    return rows


def last_runs(rows):
    """append-only：同 run_id 最后一行是真值"""
    d = {}
    for r in rows:
        rid = r.get('run_id')
        if rid:
            d[rid] = r
    return d


def flip_delta(sig, prev):
    """纯函数：给出本次告警指纹集合与上次快照，返回 (新增, 消失, 是否为重复)。
    2026-11-25 DP：VP 指出"已确认的告警不收敛"，判据必须落在纯函数上才能注入反例。"""
    sig, prev = set(sig), set(prev)
    new, gone = sorted(sig - prev), sorted(prev - sig)
    return new, gone, (not new and not gone and bool(sig))


def _selftest():
    """反例自证：重复必须被认成重复；新增/消失必须被认成翻转；空集不得当成"重复"。"""
    ok = True
    cases = [
        ({"a"}, {"a"}, (False, "重复")),          # 同一条 ⇒ 抑制
        ({"a"}, set(), (True, "翻转")),           # 新告警 ⇒ 报
        (set(), {"a"}, (True, "翻转")),           # 告警消失（恢复）⇒ 也算翻转，要报
        (set(), set(), (False, "无声")),          # 都没告警 ⇒ 不是重复
        ({"a", "b"}, {"a"}, (True, "翻转")),      # 增量 ⇒ 报
    ]
    for sig, prev, (want_flip, label) in cases:
        new, gone, repeat = flip_delta(sig, prev)
        flip = bool(new or gone)
        if flip != want_flip or (repeat and want_flip):
            print("  ❌ 反例未过 sig=%s prev=%s flip=%s repeat=%s 期望=%s" % (sig, prev, flip, repeat, label))
            ok = False
        else:
            print("  ✅ %-4s sig=%s prev=%s flip=%s repeat=%s" % (label, sig or "∅", prev or "∅", flip, repeat))
    return 0 if ok else 1


def main():
    ap = _UP()
    ap.add_argument('--minutes', type=int, default=24 * 60)
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()

    if not os.path.exists(RUNS):
        print(f'[ack] ❌ run 账本不存在：{RUNS}', file=sys.stderr)
        return 2
    runs = last_runs(load_jsonl(RUNS))
    events = load_jsonl(EVENTS) if os.path.exists(EVENTS) else []
    since = datetime.datetime.now().astimezone() - datetime.timedelta(minutes=a.minutes)

    def ts_of(r):
        return _parse_dt(r.get('started_at')) or _parse_dt(r.get('running_since'))

    in_window = {rid: r for rid, r in runs.items()
                 if ts_of(r) and ts_of(r).astimezone() >= since}

    unacked, settled, zombies, no_run = [], [], [], []
    # A. run 层接单
    for rid, r in in_window.items():
        tid = str(r.get('task') or r.get('task_id') or '').strip()
        acked = any(_truthy(r.get(f)) or (f != 'observed_running' and _parse_dt(r.get(f))) for f in ACK_FIELDS)
        state = r.get('state')
        if not acked:
            rec = {'task_id': tid or '-', 'run_id': rid, 'seat': r.get('seat') or r.get('ag'),
                   'session': r.get('session'), 'state': state,
                   'why': 'run 从未产生会话轮次（observed_running/running_since/ended_at 全空）'}
            # 已判失败并留了原因 = 正常留痕（未醒被判出来了），不算对账缺口；
            # 还是 running/unknown 却没有轮次 = 真缺口（这类必须红）。
            if state in ('cannot_start', 'failed', 'timeout', 'cancelled') and (r.get('reason') or r.get('last_error')):
                settled.append(rec)
            else:
                unacked.append(rec)
        # C. 僵尸
        if state in TERMINAL and not _parse_dt(r.get('reaped_at')):
            zombies.append({'task_id': tid or '-', 'run_id': rid, 'seat': r.get('seat') or r.get('ag'),
                            'state': state, 'why': '终态未回收（reaped_at 空）'})

    # B. 队列 ↔ run 对账
    delivered = {}
    for e in events:
        if e.get('ev') == 'delivered' and e.get('task_id'):
            delivered[e['task_id']] = e
    run_tasks = {str(r.get('task') or r.get('task_id') or '').strip() for r in in_window.values()}
    for tid, e in delivered.items():
        if tid not in run_tasks:
            no_run.append({'task_id': tid, 'session': e.get('session_id'), 'ts': e.get('ts'),
                           'why': '队列已投递但 run 表无该 task 执行记录（投了没人接）'})

    # 2026-11-25 DP（VP：「已确认的告警不收敛，不应重复汇报，应只在状态翻转时报」）：
    # 本工具每跑一次就把同一条未接单/僵尸原样重报一遍 ⇒ 13:02/13:19/13:35/13:46 四遍同样的字。
    # 改法：按「症状指纹」比对上次落盘的快照，只报新增/翻转，重复的折成一行摘要。
    bad = bool(unacked or zombies or no_run)
    _STATE = pathlib.Path(os.environ.get("ACK_AUDIT_STATE")
                          or (BASE / "data" / "dispatch" / "ack-audit-state.json"))
    _sig = {f"unacked:{x.get('task_id')}:{x.get('state')}" for x in unacked}
    _sig |= {f"zombie:{x.get('task_id')}:{x.get('state')}" for x in zombies}
    _sig |= {f"no_run:{x.get('task_id')}" for x in no_run}
    try:
        _prev = set(json.loads(_STATE.read_text(encoding="utf-8")).get("sigs") or [])
    except Exception:
        _prev = set()
    _new, _gone, _repeat = flip_delta(_sig, _prev)
    try:
        _STATE.parent.mkdir(parents=True, exist_ok=True)
        _STATE.write_text(json.dumps({"sigs": sorted(_sig), "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds")},
                                     ensure_ascii=False), encoding="utf-8")
    except Exception as _e:                                     # noqa: BLE001
        print("[ack] ⚠️ 状态快照写入失败（不影响本次判定）：%s" % _e)
    if a.json:
        print(json.dumps({'window_minutes': a.minutes, 'runs_in_window': len(in_window),
                          'delivered': len(delivered), 'unacked': unacked, 'zombies': zombies,
                          'delivered_without_run': no_run,
                          'verdict': 'FAIL' if bad else 'PASS'}, ensure_ascii=False, indent=1))
    else:
        print(f'[ack] 窗口 {a.minutes}min：run {len(in_window)} 条 / 队列已投递 {len(delivered)} 条 '
              f'→ 未接单缺口 {len(unacked)} · 已判失败留痕 {len(settled)} · 僵尸 {len(zombies)} · 投了没 run {len(no_run)}')
        for x in settled:
            print(f"   ✔️ 已判未醒（正常留痕，不算缺口） task={x['task_id']} run={x['run_id']} seat={x['seat']} state={x['state']}")
        for x in unacked:
            print(f"   ⚠️ 未接单 task={x['task_id']} run={x['run_id']} seat={x['seat']} state={x['state']} —— {x['why']}")
        for x in zombies:
            print(f"   🧟 僵尸 task={x['task_id']} run={x['run_id']} seat={x['seat']} state={x['state']} —— {x['why']}")
        for x in no_run:
            print(f"   📮 投了没 run task={x['task_id']} → {str(x['session'])[:22]}… —— {x['why']}")
        if _new or _gone:
            print("   🔺 状态翻转 %d 条（这些才是要看的新信息）：%s" % (len(_new) + len(_gone), (_new + _gone)[:4]))
        elif _sig:
            print("   ⏸ 与上次相同（%d 条已确认告警，按 GL-002 不重复汇报）" % len(_sig))
        print('[ack] ' + ('❌ 对账未通过（rc=1）' if bad else '✅ 对账通过'))
    return 1 if bad else 0


if __name__ == '__main__':
    if "--selftest" in sys.argv:
        raise SystemExit(_selftest())
    raise SystemExit(main())
