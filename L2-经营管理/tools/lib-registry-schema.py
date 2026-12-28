#!/usr/bin/env python3
"""调度登记表行校验（② 判据的 schema 真源，单一出处）。

为什么单独成文件：2026-11-25 发现 `_test-ft-acceptance.py` 里的白名单内联在断言里，
只有 `("schedule","unschedule")`，而 `dispatch-poll.py` 还会合法写出
`schedule-fired`（真触发）与 `schedule-skipped`（本轮已入队而跳过）
⇒ 第一次真触发之后该断言**永久红**（换谁都红）。

把 schema 抽出来后：实现新增事件类型时**只需改这一处**，判据与自测共用，
不会再出现"实现往前走了、判据原地不动"的静默错判。

口径（加强，不是放宽）：**每种 ev 各自校验必填字段；未知 ev 仍报红。**
"""
import json

# ev → 必填字段
REQUIRED = {
    "schedule": ("task_id", "session_id", "every_sec"),
    "unschedule": ("task_id",),
    "schedule-fired": ("task_id", "ts"),
    "schedule-skipped": ("task_id", "ts"),
}


def validate_lines(lines):
    """返回 (rows, broken)。broken 是 ["L3 ev 非法:xxx", …] 形式的人类可读说明。"""
    rows, broken = 0, []
    for i, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except Exception:
            broken.append(f"L{i} 非法 JSON")
            continue
        ev = d.get("ev")
        if ev not in REQUIRED:
            broken.append(f"L{i} ev 非法:{ev}")
        else:
            miss = [k for k in REQUIRED[ev] if not d.get(k)]
            if miss:
                broken.append(f"L{i} {ev} 缺 {'/'.join(miss)}")
        rows += 1
    return rows, broken
