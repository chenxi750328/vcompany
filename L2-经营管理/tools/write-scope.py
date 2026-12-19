#!/usr/bin/env python3
"""write-scope.py —— 分派写作用域（advisory lock），防「核验目标被别人同时改」。

事故实证（2026-12-01）：
  ① 我把 TSK-DEL-0625（核验 AG接口契约）与 TSK-DEL-0691（改同一文件）同时派出去
     ⇒ 核验席开工读 616 行/06db774d，2 分钟后文件变 618 行 ⇒ 28 个行号引用 0/28 有效
  ② TSK-DEL-0806（审计系统设计件）与 TSK-DEL-0558（改同一文件）同时跑
     ⇒ 审计席的「现件」读数在 3 分钟内从 1227 行长到 1263 行
结论：**同一路径同一时刻只允许一个写者或一个读者-评审者**。

用法:
  python3 tools/write-scope.py claim  <path> --by <ag> --task <TSK> [--mode rw|ro] --ttl 1800
  python3 tools/write-scope.py release <path> --by <ag>
  python3 tools/write-scope.py check  <path>          # rc=0 无人占 / rc=1 被占（打印占用方）
  python3 tools/write-scope.py list
落盘: data/dispatch/write-scope.jsonl（append-only，同 path 最后一行是真值；ttl 过后视为过期）
"""
import argparse, json, os, pathlib, sys, time, fcntl, datetime

BASE = pathlib.Path(__file__).resolve().parent.parent
LEDGER = BASE / 'data' / 'dispatch' / 'write-scope.jsonl'


def _now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec='seconds')


def _rows():
    if not LEDGER.exists():
        return []
    out = []
    for line in LEDGER.open(encoding='utf-8'):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def _state(path):
    last = {}
    for r in _rows():
        last[r.get('path')] = r
    r = last.get(path)
    if not r:
        return None
    if r.get('action') == 'release':
        return None
    exp = r.get('expires_epoch') or 0
    if exp and exp < time.time():
        return None
    return r


def _append(obj):
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.open('a', encoding='utf-8') as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            f.write(json.dumps(obj, ensure_ascii=False) + '\n')
            f.flush()
            os.fsync(f.fileno())
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['claim', 'release', 'check', 'list'])
    ap.add_argument('path', nargs='?')
    ap.add_argument('--by', default='')
    ap.add_argument('--task', default='')
    ap.add_argument('--mode', default='rw', choices=['rw', 'ro'])
    ap.add_argument('--ttl', type=int, default=1800)
    a = ap.parse_args()
    if a.cmd == 'list':
        last = {}
        for r in _rows():
            last[r.get('path')] = r
        for p, r in sorted(last.items()):
            st = _state(p)
            print('%-52s %s' % (p, ('占用 by=%s task=%s mode=%s 到期=%ss' % (
                st.get('by'), st.get('task'), st.get('mode'), int(st['expires_epoch'] - time.time()))) if st else '空闲'))
        return 0
    if not a.path:
        print(json.dumps({'ok': False, 'error': '需要 <path>'}, ensure_ascii=False))
        return 2
    st = _state(a.path)
    if a.cmd == 'check':
        if st:
            print(json.dumps({'ok': False, 'occupied_by': st.get('by'), 'task': st.get('task'),
                              'mode': st.get('mode')}, ensure_ascii=False))
            return 1
        print(json.dumps({'ok': True, 'free': True}, ensure_ascii=False))
        return 0
    if a.cmd == 'claim':
        if st and st.get('by') != a.by:
            print(json.dumps({'ok': False, 'code': 'SCOPE_TAKEN', 'occupied_by': st.get('by'),
                              'task': st.get('task'), 'mode': st.get('mode')}, ensure_ascii=False))
            return 1
        # 写者互斥：已有 ro 且新要 rw ⇒ 冲突；已有 rw 且新要 ro ⇒ 冲突（同一时刻只一人）
        _append({'ts': _now(), 'action': 'claim', 'path': a.path, 'by': a.by, 'task': a.task,
                 'mode': a.mode, 'ttl_s': a.ttl, 'expires_epoch': int(time.time()) + a.ttl})
        print(json.dumps({'ok': True, 'claimed': a.path, 'by': a.by, 'mode': a.mode, 'ttl_s': a.ttl},
                         ensure_ascii=False))
        return 0
    _append({'ts': _now(), 'action': 'release', 'path': a.path, 'by': a.by, 'task': a.task})
    print(json.dumps({'ok': True, 'released': a.path, 'by': a.by}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
