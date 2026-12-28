#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""batch_write.py —— 批量写入两档检测（R-20261222 实现面）

为什么（R-20261222 正文，总裁 2026-11-29 批）：
  批量写入判定建议两档报：
    ≥50 同秒键 = batch_write（进判定）
    ≥20 同秒键 = small_batch（只作提示）
  理由：判定件只该报确定的，提示档给趋势；
       为抓 20 条的而调低阈值，会把正常并发打成批量写入。

  ⇒ 本件就是那个"两档检测"的机制：判定件用 classify() 报 batch_write（确定的），
     趋势档给 small_batch（提示），低于 20 的不算批量（正常并发）。
     阈值是声明常量，判定件引用它而不是自己写死数字——改阈值只改这一处。

阈值（R-20261222 正文原值，不得擅改）：
  batch_write  ≥ 50 同秒键（进判定）
  small_batch  ≥ 20 同秒键（只作提示，< 50）

用法（供其他报表件引用）：
  from batch_write import classify, classify_writes, batch_write, small_batch
  classify(60)              # → "batch_write"
  classify(30)              # → "small_batch"
  classify(10)              # → None（正常并发，不算批量）
  classify_writes([1]*55)   # → "batch_write"（55 个同秒键）

退出码（judge 域，本件是判据件）：
  0 = 分类成功／列出阈值
  3 = 输入异常（非整数／负数）
"""
import sys
from collections import Counter

# ★ 阈值是**声明常量**（AST 常量），不是注释。
#   R-20261222 要求"批量写入判定建议两档报"，本两行就是那个声明面：
#   batch_write ≥50（进判定）、small_batch ≥20（只提示）。
#   判定件引用这两个常量而不是自己写死数字——改阈值只改这一处，不产生第二份判据。
batch_write = 50   # ≥50 同秒键 = batch_write（进判定）
small_batch = 20   # ≥20 同秒键 = small_batch（只作提示）


def classify(count):
    """按同秒键数分类批量写入。
    返回 "batch_write"（≥50）｜"small_batch"（≥20）｜None（<20，正常并发，不算批量）。
    count 必须是非负整数，否则抛 ValueError。
    """
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise ValueError("count 必须是非负整数")
    if count >= batch_write:
        return "batch_write"
    if count >= small_batch:
        return "small_batch"
    return None


def classify_writes(timestamps):
    """按"同秒键"数分类批量写入（timestamps 是写入时刻列表，单位秒）。
    取同秒键的最大值分类：≥50 → "batch_write"｜≥20 → "small_batch"｜<20 → None。
    """
    if not timestamps:
        return None
    counts = Counter(timestamps)
    max_count = max(counts.values())
    return classify(max_count)


def thresholds():
    """返回阈值声明（供报表打印"判定件报的是哪个档、分母多少"）。"""
    return {"batch_write": batch_write, "small_batch": small_batch}


def main():
    import argparse
    ap = argparse.ArgumentParser(description="批量写入两档检测（R-20261222）")
    ap.add_argument("--count", type=int, help="同秒键数")
    ap.add_argument("--timestamps", nargs="*", type=int, help="写入时刻列表（秒）")
    ap.add_argument("--thresholds", action="store_true", help="列出阈值")
    a = ap.parse_args()
    if a.thresholds:
        t = thresholds()
        print(f"batch_write ≥ {t['batch_write']}（进判定）")
        print(f"small_batch ≥ {t['small_batch']}（只提示）")
        return 0
    if a.timestamps is not None:
        result = classify_writes(a.timestamps)
        label = result if result else "None（正常并发，不算批量）"
        print(f"timestamps={len(a.timestamps)} 个 → {label}")
        return 0
    if a.count is not None:
        try:
            result = classify(a.count)
        except ValueError as e:
            print(f"UNJUDGEABLE:DATA_MISSING {e}", file=sys.stderr)
            return 3
        label = result if result else "None（正常并发，不算批量）"
        print(f"count={a.count} → {label}")
        return 0
    ap.print_help()
    return 3


if __name__ == "__main__":
    sys.exit(main())
