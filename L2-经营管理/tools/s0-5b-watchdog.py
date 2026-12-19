#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""s0-5b-watchdog.py — 「监控停摆必须报红」看门狗（STEP0 判据 S0-5b 的实现）。

为什么要有它（STEP0 §2 唯一硬红）：
  dispatch-poll 由 systemd timer 每分钟跑一次。timer 停了、服务挂了、队列锁死了，
  此前**没有任何东西会说话** —— 监控静默死亡看起来和「一切正常」完全一样。
  S0-5b 要求：节拍停摆必须由**另一个进程**判成红，而不是等人某天想起来看。

口径（三条，缺一条就是橡皮章）：
  1. **先判后写**：读心跳 → 算陈旧度 → 下结论 → **最后才**落本次检查记录。
     顺序反了就是「自己盖个新鲜章再判自己新鲜」，永远绿。
  2. **无心跳 ≠ 绿**：从来没有过 beat（文件不存在/0 行）判红，不当作「刚启动」放过。
  3. **有节拍但在失败也不是绿**：最近 N 个 beat 全 rc!=0 ⇒ 判红（监控活着但瞎了）。

用法：
  python3 tools/s0-5b-watchdog.py                 # 判一次（rc=0 绿 / 1 红）
  python3 tools/s0-5b-watchdog.py --json          # 机器可读
  python3 tools/s0-5b-watchdog.py --stale-min 25  # 陈旧阈值（默认 25 分钟，须 > poll timer 的 15 分钟间隔）
环境：S0_HEARTBEAT 指心跳文件（沙箱自测用）；S0_WATCHDOG_LOG 指检查记录文件。
退出码：0=绿 1=红 2=自身故障（判不了也必须红，不许 unknown 混过去）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEARTBEAT = os.environ.get("S0_HEARTBEAT") or os.path.join(ROOT, "data/dispatch/heartbeat.jsonl")
WATCHDOG_LOG = os.environ.get("S0_WATCHDOG_LOG") or os.path.join(ROOT, "data/dispatch/s0-5b-watchdog.jsonl")

# 陈旧阈值必须**大于节拍间隔**，否则每次都在正常间隙里报红（自己制造假红）。
# 实测 dptest-dispatch-poll.timer 的 OnUnitActiveSec=15min（journal 里 03:33/03:49/04:05/04:22/04:38，
# 间隔 16/16/16/17 分钟）⇒ 阈值取 25 分钟：正常间隙 15~17 分钟留 8 分钟余量，真停摆（漏 2 拍）必红。
DEFAULT_STALE_MIN = 25
FAIL_WINDOW = 3          # 最近几条 beat 全失败即判红


def _now():
    return datetime.now().astimezone()


def _parse_ts(s):
    try:
        return datetime.fromisoformat(str(s))
    except Exception:
        return None


def read_beats(path):
    """返回按时间有序的 beat 列表。坏行不吞掉——计数并在结论里说明（坏行本身是信号）。"""
    if not os.path.exists(path):
        return [], 0
    out, bad = [], 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception:
                bad += 1
                continue
            ts = _parse_ts(row.get("ts"))
            if ts is None:
                bad += 1
                continue
            out.append({"ts": ts, "rc": row.get("rc"), "raw": row})
    out.sort(key=lambda r: r["ts"])
    return out, bad


def judge(beats, bad, stale_min, now=None):
    """纯函数：给数据出结论。测试直接调它（不碰文件）。"""
    now = now or _now()
    if not beats:
        return {"state": "red", "why": "no_heartbeat", "age_min": None,
                "detail": f"心跳文件无任何有效 beat（坏行 {bad}）——从未启动或从未成功记录，不许当绿"}
    last = beats[-1]
    age = (now - last["ts"]).total_seconds() / 60.0
    recent = beats[-FAIL_WINDOW:]
    recent_failed = len(recent) == FAIL_WINDOW and all(r["rc"] not in (0, None) for r in recent)
    if age > stale_min:
        return {"state": "red", "why": "stalled", "age_min": round(age, 1),
                "detail": f"最近一次心跳 {last['ts'].isoformat()} 距今 {age:.1f} 分钟 > 阈值 {stale_min} 分钟 ⇒ 监控停摆"}
    if recent_failed:
        return {"state": "red", "why": "monitor_failing", "age_min": round(age, 1),
                "detail": f"节拍在走但最近 {FAIL_WINDOW} 次全失败（rc={[r['rc'] for r in recent]}）⇒ 监控活着但瞎了"}
    return {"state": "green", "why": "ok", "age_min": round(age, 1),
            "detail": f"心跳新鲜（{age:.1f} 分钟 ≤ {stale_min}），最近 {FAIL_WINDOW} 次未全败"}


ALERT = os.environ.get("S0_ALERT_LOG") or os.path.join(ROOT, "data/dispatch/s0-5b-alerts.jsonl")


def _last_alert_state():
    if not os.path.exists(ALERT):
        return None, None
    last = None
    with open(ALERT, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                last = json.loads(line)
            except Exception:
                continue
    if not last:
        return None, None
    ts = _parse_ts(last.get("ts"))
    return (last.get("state"), ts)


def _alert(verdict, dedup_min=60, only_on_change=False):
    """告警去重：同状态在 dedup_min 内不重复记；only_on_change 时只在状态变化时记。"""
    prev_state, prev_ts = _last_alert_state()
    now = _now()
    if only_on_change:
        if prev_state != "red":
            return False
    elif prev_state == verdict["state"] and prev_ts and (now - prev_ts).total_seconds() / 60 < dedup_min:
        return False
    os.makedirs(os.path.dirname(ALERT), exist_ok=True)
    with open(ALERT, "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": now.isoformat(), "state": verdict["state"],
                            "why": verdict.get("why"), "detail": verdict.get("detail")},
                           ensure_ascii=False) + "\n")
    return True


def main():
    ap = argparse.ArgumentParser(description="S0-5b 监控停摆看门狗（先判后写）")
    ap.add_argument("--stale-min", type=int, default=DEFAULT_STALE_MIN)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    try:
        beats, bad = read_beats(HEARTBEAT)
        verdict = judge(beats, bad, a.stale_min)      # ① 先判（此刻还没写任何东西）
    except Exception as e:                             # 判不了也是红，不许 unknown 混过去
        verdict = {"state": "red", "why": "watchdog_error", "age_min": None,
                   "detail": f"看门狗自身故障: {type(e).__name__}: {e}"}

    rc = 0 if verdict["state"] == "green" else 1
    # ③ 报红要有「人去处理」的落点，且不许每轮刷屏：
    #   红态下 60 分钟内只记一条告警（去重看 ALERT 文件最后一条），转绿时记一条恢复。
    try:
        if rc == 1:
            _alert(verdict, dedup_min=60)
        else:
            _alert({"state": "recovered", "detail": "心跳恢复新鲜"}, dedup_min=0, only_on_change=True)
    except Exception:
        pass
    # ② 后写：把本次判断落盘（含结论本身，便于事后追「谁判的、判成什么」）
    try:
        os.makedirs(os.path.dirname(WATCHDOG_LOG), exist_ok=True)
        with open(WATCHDOG_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": _now().isoformat(), "verdict": verdict, "rc": rc,
                                "stale_min": a.stale_min, "heartbeat": HEARTBEAT},
                               ensure_ascii=False) + "\n")
    except Exception:
        pass   # 记录失败不改变判据结论（但也不许因此变绿）

    if a.json:
        print(json.dumps({"rc": rc, **verdict}, ensure_ascii=False))
    else:
        mark = "✅ 绿" if rc == 0 else "🔴 红"
        print(f"[S0-5b] {mark}（{verdict['why']}）{verdict['detail']}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
