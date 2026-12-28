#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""假 PP（Preprocessing）心跳发生器 —— P0 用（设计 §9-P0：先不接真 PP，用假 PP 心跳验证 CB 回退）。

职责（机械，零 LLM）：
- 周期性写 reports/preproc-heartbeat.json（{ts, status, batch_id, level_seq, session}），间隔默认 30s（设计 60s）。
- 写 reports/preproc-session.json（{session, pid, started_at, status}）—— CB 启动读它，缺失则 FALLBACK（SR-02）。
- append reports/cere-preproc.log（审计行，JSONL）。
- 进程被 kill -9 后停止写心跳 ⇒ 心跳变 stale ⇒ CB 判 DOWN ⇒ FALLBACK 直发 Main（A5）。

用法：
  python3 tools/preproc-fake-pp.py --interval 30          # 常驻（每 30s 写一次心跳）
  python3 tools/preproc-fake-pp.py --once                  # 只写一次（初始化/测试）
  python3 tools/preproc-fake-pp.py --status                # 打印当前心跳状态后退出
  后台常驻：nohup python3 tools/preproc-fake-pp.py --interval 30 > reports/preproc-fake-pp.out 2>&1 &

kill 后 CB ≤180s(3 tick) 内判 DOWN 并 FALLBACK。恢复：重启本进程（TC-A5-01）。
"""

import json
import os
import sys
import time

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.environ.get("DPT_ROOT") or "/home/cx/dptest"
HB = os.path.join(ROOT, "reports", "preproc-heartbeat.json")
SES = os.path.join(ROOT, "reports", "preproc-session.json")
LOG = os.path.join(ROOT, "reports", "cere-preproc.log")
PRE_SESSION = "PRE_SESSION"


def _atomic_write_json(path, obj):
    """原子写 JSON（tmp + rename），避免 CB 读到半截文件。"""
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp.%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _log_line(event, **extra):
    line = {"ts": int(time.time()), "event": event, "pid": os.getpid(), "session": PRE_SESSION}
    line.update(extra)
    d = os.path.dirname(LOG)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")


def write_heartbeat(batch_id=None, level_seq=1, status="READY"):
    ts = int(time.time())
    hb = {
        "ts": ts,
        "status": status,
        "batch_id": batch_id or ("fake-batch-%d" % ts),
        "level_seq": level_seq,
        "session": PRE_SESSION,
        "pid": os.getpid(),
    }
    _atomic_write_json(HB, hb)
    ses = {
        "session": PRE_SESSION,
        "pid": os.getpid(),
        "started_at": int(time.time()),
        "status": status,
    }
    _atomic_write_json(SES, ses)
    _log_line("heartbeat", status=status, batch_id=hb["batch_id"], level_seq=level_seq)
    return ts


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def main():
    ap = _UP(description="假 PP 心跳发生器（P0）")
    ap.add_argument("--interval", type=int, default=30, help="心跳间隔秒（默认 30，设计 60s）")
    ap.add_argument("--once", action="store_true", help="只写一次心跳后退出")
    ap.add_argument("--status", action="store_true", help="打印当前心跳状态后退出")
    ap.add_argument("--stale-test", type=int, default=0, help="（测试）写一个 ts 回退 N 秒的心跳，模拟 stale；0=正常")
    args = ap.parse_args()

    if args.status:
        try:
            with open(HB, encoding="utf-8") as f:
                hb = json.load(f)
            age = int(time.time()) - int(hb.get("ts", 0))
            print(json.dumps({"ok": True, "heartbeat": hb, "age_sec": age}, ensure_ascii=False))
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 0

    if args.stale_test > 0:
        # 测试用：写一个「过去」的心跳，让 CB 判 stale
        ts = int(time.time()) - args.stale_test
        hb = {"ts": ts, "status": "READY", "batch_id": "fake-stale", "level_seq": 1,
              "session": PRE_SESSION, "pid": os.getpid()}
        _atomic_write_json(HB, hb)
        _log_line("heartbeat-stale-test", ts=ts, back_sec=args.stale_test)
        print("stale heartbeat written (ts=%d, back=%ds)" % (ts, args.stale_test))
        return 0

    # 首次：立即写一次（初始化心跳 + session + 日志）
    first_ts = write_heartbeat(batch_id="fake-init", level_seq=1)
    print("preproc-fake-pp started pid=%d first_ts=%d interval=%ds" %
          (os.getpid(), first_ts, args.interval), flush=True)
    if args.once:
        return 0

    seq = 1
    try:
        while True:
            time.sleep(args.interval)
            seq += 1
            write_heartbeat(batch_id="fake-batch-%d" % seq, level_seq=seq)
    except KeyboardInterrupt:
        _log_line("shutdown")
        return 0


if __name__ == "__main__":
    sys.exit(main())
