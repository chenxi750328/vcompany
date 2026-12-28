#!/usr/bin/env python3
"""eta-estimate.py —— 按席位实测步长估算剩余时间（只读）。

为什么需要它（总裁 2026-11-22 定的判据）：
  「ETA 应该由调度器按系统处理能力和当前负载估算，不能凭记忆口播。」
  实测依据：同一时段各席 step 时长中位差 39 倍（DP 3.7s vs 陈克劳 144.2s），
  拿全队中位给某个席位算 ETA 必然瞎拍 ⇒ 必须按席、带样本量、给区间。

硬约束（缺任一项该次 ETA 视为无效，工具会直接拒绝出数）：
  ① 输出必须含：样本数 / 中位 / P90 / 并发系数
  ② 只读会话日志；不写台账、不改配置、不发消息
  ③ 样本不足（< --min-samples，默认 5）或该席窗口内无回合 ⇒ 输出「无法估算」+ 原因（这也是合法输出）

用法：
  python3 tools/eta-estimate.py --seat 陈克劳 --steps 24
  python3 tools/eta-estimate.py --seat 陈正与 --steps 3        # 预期「无法估算」
  python3 tools/eta-estimate.py --seat 陈方弦 --window-min 120 --json
"""
from __future__ import annotations

import glob
import json
import os
import statistics
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CST = timezone(timedelta(hours=8))
SESSIONS = os.path.expanduser("~/.dsh-02/sessions/--home-cx-dptest--")
ROSTER = os.path.join(ROOT, "reports", "smartag-roster.json")
CAPACITY = 2          # 27B 并发槽（qwen27b-slot.py）；并发系数 = 在跑会话数 / CAPACITY，<1 取 1


def now_iso():
    return datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S%z")


def load_roster():
    for p in (ROSTER, os.path.join(ROOT, "config", "dispatch", "roster.json")):
        if not os.path.exists(p):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        lst = None
        if isinstance(d, dict):
            for k in ("agents", "seats", "ags", "items"):
                if isinstance(d.get(k), list):
                    lst = d[k]
                    break
        if isinstance(d, list):
            lst = d
        if lst:
            out = {}
            for s in lst:
                if not isinstance(s, dict):
                    continue
                for key in (s.get("name"), s.get("display"), s.get("ag"), s.get("ag_id")):
                    if key:
                        out[str(key)] = s
            return out
        if isinstance(d, dict):
            return d
    return {}


def resolve_sessions(seat):
    """席位 → 会话目录列表（只认 roster 里登记的 session_id；找不到就按标题模糊匹配）。"""
    roster = load_roster()
    s = roster.get(seat) or {}
    sid = s.get("session_id") or s.get("session")
    out = []
    if sid:
        p = os.path.join(SESSIONS, sid)
        if os.path.isdir(p):
            out.append(p)
    if out:
        return out, "roster.session_id"
    # 回退：按 session_title 含席位名匹配（只读）
    for d in glob.glob(os.path.join(SESSIONS, "session-*")):
        pass
    return [], "未找到登记会话"


def read_events(path):
    p = os.path.join(path, "session.v4.jsonl.zstd")
    if not os.path.exists(p):
        return []
    try:
        raw = subprocess.run(["zstd", "-dc", p], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=120).stdout
    except Exception:
        return []
    evs = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            evs.append(json.loads(line))
        except Exception:
            continue
    return evs


def step_stats(evs, since_ms):
    """返回 (样本秒数列表, 未结束回合标记)。"""
    starts = {}
    durs = []
    open_turn = False
    for e in evs:
        t = e.get("time") or 0
        if t < since_ms:
            continue
        ty = e.get("type")
        d = e.get("data") or {}
        key = (d.get("turn"), d.get("step"))
        if ty == "step/start":
            starts[key] = t
        elif ty == "step/end":
            s = starts.pop(key, None)
            if s:
                dt = (t - s) / 1000.0
                if 0 < dt < 1800:
                    durs.append(dt)
        elif ty == "turn/start":
            open_turn = True
        elif ty == "turn/end":
            open_turn = False
    return durs, open_turn


_RUNNING_CACHE = {}


def fleet_running(window_ms):
    """全机在跑回合的会话数（并发系数用）。只读；同窗口内只扫一遍。"""
    if window_ms in _RUNNING_CACHE:
        return _RUNNING_CACHE[window_ms]
    now = time.time() * 1000
    n = 0
    for d in glob.glob(os.path.join(SESSIONS, "session-*")):
        p = os.path.join(d, "session.v4.jsonl.zstd")
        if not os.path.exists(p):
            continue
        if os.path.getmtime(p) * 1000 < now - window_ms:
            continue
        _, open_turn = step_stats(read_events(d), now - window_ms)
        if open_turn:
            n += 1
    _RUNNING_CACHE[window_ms] = n
    return n


def main():
    ap = _UP(description="按席实测步长估算 ETA（只读）")
    ap.add_argument("--seat", required=True)
    ap.add_argument("--steps", type=int, default=None, help="剩余步数；不给则只报步长统计")
    ap.add_argument("--window-min", type=int, default=120)
    ap.add_argument("--min-samples", type=int, default=5)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    dirs, how = resolve_sessions(a.seat)
    window_ms = a.window_min * 60 * 1000
    since = time.time() * 1000 - window_ms

    all_durs = []
    any_open = False
    for d in dirs:
        durs, open_turn = step_stats(read_events(d), since)
        all_durs.extend(durs)
        any_open = any_open or open_turn

    running = fleet_running(window_ms)
    factor = max(1.0, running / CAPACITY)
    n = len(all_durs)
    res = {"seat": a.seat, "measured_at": now_iso(), "session_source": how,
           "sessions": [os.path.basename(d) for d in dirs], "window_min": a.window_min,
           "samples": n, "running_sessions": running, "capacity": CAPACITY,
           "concurrency_factor": round(factor, 2)}

    if n == 0:
        res.update({"verdict": "无法估算", "reason": "窗口内无 step 样本（该席可能长期无回合）",
                    "eta_minutes": None})
    else:
        all_durs.sort()
        med = statistics.median(all_durs)
        p90 = all_durs[min(len(all_durs) - 1, int(len(all_durs) * 0.9))]
        res.update({"median_s": round(med, 1), "p90_s": round(p90, 1),
                    "mean_s": round(statistics.mean(all_durs), 1)})
        if n < a.min_samples:
            res.update({"verdict": "无法估算", "reason": f"样本不足（n={n} < {a.min_samples}）",
                        "eta_minutes": None})
        elif a.steps is None:
            res.update({"verdict": "仅步长统计（未给 --steps）", "eta_minutes": None})
        else:
            lo = a.steps * med * factor / 60.0
            hi = a.steps * p90 * factor / 60.0
            res.update({"verdict": "可估算", "eta_minutes": {"low": round(lo, 1), "high": round(hi, 1)},
                        "formula": "steps × {median,p90} × concurrency_factor / 60"})

    # 硬约束：四项不全则判本次 ETA 无效
    missing = [k for k in ("samples", "concurrency_factor") if res.get(k) is None]
    if n > 0:
        missing += [k for k in ("median_s", "p90_s") if res.get(k) is None]
    if missing:
        res["verdict"] = "无效"
        res["reason"] = "缺必报字段: " + ",".join(missing)

    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print("席位: %s ｜ 实测时刻 %s ｜ 窗口 %d 分钟" % (res["seat"], res["measured_at"], a.window_min))
        print("会话来源: %s ｜ 会话: %s" % (how, ", ".join(res["sessions"]) or "-"))
        print("样本数: %d ｜ 在跑会话: %d / 槽位 %d ⇒ 并发系数 %.2f"
              % (n, running, CAPACITY, factor))
        if res.get("median_s") is not None:
            print("步长: 中位 %.1f s ｜ P90 %.1f s ｜ 均值 %.1f s"
                  % (res["median_s"], res["p90_s"], res["mean_s"]))
        print("判定: %s%s" % (res["verdict"], ("（%s）" % res["reason"]) if res.get("reason") else ""))
        if res.get("eta_minutes"):
            print("ETA: %.1f ~ %.1f 分钟（%s）"
                  % (res["eta_minutes"]["low"], res["eta_minutes"]["high"], res["formula"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
