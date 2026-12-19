"""G5 完成态分位数（TSK-DEC-0362=A，总裁 2026-11-22 18:49 经 VP 转达）

口径：
  · 只统计**已完成** task —— 日志里有 `slot release: … stop processing` 行才算
  · 进行中的 task（只有 print_timing、无 release）一律不计入
  · 报耗时 P50/P90 与吞吐 tg P50/P90；样本 N≥20 才用于判定
为什么改：旧口径取"日志最后一行"，一个超长在跑 turn 就能把 G5 拉成告警（实测
724735 这类 n_gen 8000+ 的长 turn 会把窗口均值拖到 21~22 tok/s），那是统计错误。
"""
import re

G5_MIN_COMPLETED = 20


def log_seconds(stamp):
    """llama.cpp 时间戳 a.b.c.d = 分钟.秒.毫秒.?? → 秒。"""
    try:
        a, b, c = (int(x) for x in stamp.split(".")[:3])
        return a * 60 + b + c / 1000.0
    except Exception:
        return None


def percentile(xs, q):
    if not xs:
        return None
    k = max(0, min(len(xs) - 1, int(round(q * (len(xs) - 1)))))
    return round(xs[k], 2)


def completed_task_stats(path, n=G5_MIN_COMPLETED, tail_bytes=4_000_000):
    """返回最近 n 个已完成 task 的耗时/吞吐分位数（只读文件尾部，不读全文件）。"""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - tail_bytes))
            raw = f.read().decode("utf-8", "ignore")
    except Exception:
        return {"ok": False, "reason": "log-unreadable"}

    first_seen, last_seen, last_tg, released = {}, {}, {}, {}
    for line in raw.splitlines():
        m = re.match(r"^([\d.]+) .*task (\d+)", line)
        if not m:
            continue
        ts, tid = log_seconds(m.group(1)), int(m.group(2))
        if ts is None:
            continue
        first_seen.setdefault(tid, ts)
        last_seen[tid] = ts
        mt = re.search(r"tg =\s*([0-9.]+) t/s", line)
        if mt:
            last_tg[tid] = float(mt.group(1))
        if "release:" in line and "stop processing" in line:
            released[tid] = ts

    done = sorted(released.keys(), key=lambda t: released[t])[-n:]
    in_prog = max(last_seen) if last_seen else None
    if in_prog in released:
        in_prog = None
    if not done:
        return {"ok": False, "reason": "no-completed-task", "in_progress_task_id": in_prog}

    durs = sorted(last_seen[t] - first_seen[t] for t in done if t in first_seen)
    tgs = sorted(last_tg[t] for t in done if t in last_tg)
    return {
        "ok": True,
        "completed_n": len(done),
        "last_task_id": done[-1],
        "in_progress_task_id": in_prog,
        "turn_seconds_p50": percentile(durs, 0.50),
        "turn_seconds_p90": percentile(durs, 0.90),
        "tg_p50": percentile(tgs, 0.50),
        "tg_p90": percentile(tgs, 0.90),
        "window_tasks": [done[0], done[-1]],
    }
