#!/usr/bin/env python3
"""0362=A 自测：G5 完成态分位数（VP 2026-11-22 18:49 定两条判据）

判据正例：造 3 个 10 秒的已完成 task + 省略中间值 ⇒ P50 落在 10s 附近
判据反例：只有一个超长**进行中** task ⇒ 不得把它算成 P90
"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from g5_completed import completed_task_stats, percentile

pass_n = fail_n = 0
def ok(name, cond, extra=""):
    global pass_n, fail_n
    if cond: pass_n += 1; print(f"  ✔ {name}")
    else: fail_n += 1; print(f"  ✘ {name} {extra}")

def stamp(sec):
    """把秒数写成 llama.cpp 的 分钟.秒.毫秒.000 格式"""
    return f"{int(sec // 60)}.{int(sec % 60):02d}.{int((sec % 1) * 1000):03d}.000"

def timing(tid, sec, tg):
    return f"{stamp(sec)} I slot print_timing: id  0 | task {tid} | n_gen =   100, tg = {tg:6.2f} t/s, tg_3s = {tg:6.2f} t/s"

def release(tid, sec, n=1000):
    return f"{stamp(sec)} I slot      release: id  0 | task {tid} | stop processing: n_tokens = {n}, truncated = 0"

def write(lines):
    fd, p = tempfile.mkstemp(suffix=".log")
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(lines) + "\n")
    return p

# ── 正例：3 个 10 秒 task（中间值省略）─────────────────────────
lines = []
for k, tid in enumerate([101, 102, 103]):
    t0 = k * 20.0
    lines += [timing(tid, t0, 60), timing(tid, t0 + 5.0, 60), timing(tid, t0 + 10.0, 60), release(tid, t0 + 10.0)]
p = write(lines)
r = completed_task_stats(p, n=20)
print("正例（3 个 10s 已完成）:")
ok("识别到 3 个已完成", r.get("completed_n") == 3, r)
ok("P50 落在 10s 附近（9.5~10.5）", r.get("turn_seconds_p50") is not None and 9.5 <= r["turn_seconds_p50"] <= 10.5, r.get("turn_seconds_p50"))
ok("P90 也在 10s 附近", r.get("turn_seconds_p90") is not None and 9.5 <= r["turn_seconds_p90"] <= 10.5, r.get("turn_seconds_p90"))
ok("无进行中 task 误报", r.get("in_progress_task_id") is None, r.get("in_progress_task_id"))
os.unlink(p)

# ── 反例：只有一个超长进行中 task（无 release）─────────────────
lines = [timing(999, 0.0, 6), timing(999, 60.0, 6), timing(999, 600.0, 6)]
p = write(lines)
r = completed_task_stats(p, n=20)
print("反例（只有一个超长进行中 task）:")
ok("没有已完成 task", r.get("ok") is False, r)
ok("不会算出 P90", r.get("turn_seconds_p90") is None, r.get("turn_seconds_p90"))
ok("把 999 标为进行中", r.get("in_progress_task_id") == 999, r.get("in_progress_task_id"))
os.unlink(p)

# ── 反例2：已完成若干 + 一个超长在跑 ⇒ 在跑的不能污染分位数 ──────
lines = []
for k, tid in enumerate([201, 202, 203]):
    t0 = k * 12.0
    lines += [timing(tid, t0, 55), timing(tid, t0 + 10.0, 55), release(tid, t0 + 10.0)]
lines += [timing(999, 100.0, 5), timing(999, 900.0, 5)]     # 800 秒在跑、tg=5
p = write(lines)
r = completed_task_stats(p, n=20)
print("反例2（3 个已完成 + 1 个 800s 在跑）:")
ok("只统计 3 个已完成", r.get("completed_n") == 3, r.get("completed_n"))
ok("P90 不被在跑的拉高（<11s）", r.get("turn_seconds_p90") is not None and r["turn_seconds_p90"] < 11, r.get("turn_seconds_p90"))
ok("tg P50 不被在跑的拉低（>50）", r.get("tg_p50") is not None and r["tg_p50"] > 50, r.get("tg_p50"))
ok("在跑 task 单独标出", r.get("in_progress_task_id") == 999, r.get("in_progress_task_id"))
os.unlink(p)

# ── 分位数函数边界 ────────────────────────────────────────────
print("分位数函数:")
ok("空列表 → None", percentile([], 0.5) is None)
ok("[1..10] P50 = 5.0 或 6.0", percentile(list(range(1, 11)), 0.5) in (5.0, 6.0), percentile(list(range(1, 11)), 0.5))
ok("单元素 P90 = 该值", percentile([7], 0.9) == 7.0)

print(f"\n结果：{pass_n} 通过 / {fail_n} 失败")
sys.exit(0 if fail_n == 0 else 1)
