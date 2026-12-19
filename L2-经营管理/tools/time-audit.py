#!/usr/bin/env python3
"""time-audit · 「无时区 N 处」这句话自带三类混装 —— 一条命令给全分解

## 为什么有它

2026-12-01 13:0x，我和 VP 为「无时区 345 处」这个数对了 5 次账，全都不闭合。
真因不是谁算错，是**「无时区」这个格子装了三类完全不同成因的东西**：

```
① 仅日期          '2026-12-01'                    → 没有时刻，补时区无意义
② 带微秒、无 tz    '2026-11-06T11:05:22.210628'    → Python naive datetime.isoformat() 的默认产物
                                                      **不是漏写时区，是代码用了不带 tz 的 datetime**
                                                      修法：datetime.now(timezone.utc)，不是补数据
③ 真缺时区        '2026-11-17T18:55:27'            → 有时刻、无小数、无 tz ⇒ 这才是"没写时区"
```

⇒ ★ 立：**一个格子装三类东西时，它的总数（345）既不能指导修法，也不能判断收敛 ——
   因为三类此消彼长，总数可以恒定。**

VP 立了「判缺陷恶化/收敛看增量，不看总数」—— 那条对，但还差一层：
**增量 0 只能证明「三类都没有新增」，不能证明「哪一类已消失」。**

VP 还立了「防『先比数』要靠把第三集合做成命令，不是再提醒」—— 本文件就是那条命令。

## 用法

```bash
python3 tools/time-audit.py                      # 全量分解
python3 tools/time-audit.py --delta 47            # 末 47 行的增量分解
python3 tools/time-audit.py --file data/task-registry.jsonl --fields created_ts,updated_ts,ts
```

rc: 0 = 正常出数（**不代表没坏值**）｜2 = 文件不可用
"""
import argparse
import collections
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_FILE = "data/task-registry.jsonl"
DEFAULT_FIELDS = ["created_ts", "updated_ts", "created_at", "ts"]

TZ = re.compile(r"(Z|[+-]\d{2}:?\d{2})$")
FRAC = re.compile(r"T\d{2}:\d{2}:\d{2}\.\d+")
DATEONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")

KINDS = ["有时区", "仅日期", "带微秒无tz", "真缺时区"]


def classify(v):
    """返回四类之一；空值返回 None（空不是"坏时间"，是"没时间"—— 两个分母，别混）。"""
    if v in (None, ""):
        return None
    s = str(v).strip()
    if not s:
        return None
    if TZ.search(s):
        return "有时区"
    if DATEONLY.match(s):
        return "仅日期"
    if FRAC.search(s):
        return "带微秒无tz"
    return "真缺时区"


def scan(rows, fields):
    per = collections.defaultdict(collections.Counter)
    samples = collections.defaultdict(lambda: collections.defaultdict(list))
    for r in rows:
        if not isinstance(r, dict):
            continue
        for f in fields:
            k = classify(r.get(f))
            if k is None:
                continue
            per[f][k] += 1
            if k in ("带微秒无tz", "真缺时区") and len(samples[f][k]) < 2:
                samples[f][k].append(str(r.get(f)))
    return per, samples


def report(title, per, samples, show_samples=False):
    tot = collections.Counter()
    for f in per:
        tot.update(per[f])
    print("=" * 78)
    print(title)
    print("=" * 78)
    print("%-14s %-10s %-10s %-12s %-10s" % ("字段", "有时区", "仅日期", "带微秒无tz", "真缺时区"))
    for f in per:
        d = per[f]
        print("  %-12s %-10d %-10d %-12d %-10d"
              % (f, d["有时区"], d["仅日期"], d["带微秒无tz"], d["真缺时区"]))
    print("  " + "-" * 60)
    print("  %-12s %-10d %-10d %-12d %-10d"
          % ("合计", tot["有时区"], tot["仅日期"], tot["带微秒无tz"], tot["真缺时区"]))
    print()
    bad = tot["仅日期"] + tot["带微秒无tz"] + tot["真缺时区"]
    print("  「无时区」总数 = %d  =  仅日期 %d  +  带微秒无tz %d  +  真缺时区 %d"
          % (bad, tot["仅日期"], tot["带微秒无tz"], tot["真缺时区"]))
    if bad:
        print("  ★ 三类修法不同：仅日期→打标签不填值｜带微秒→改代码 datetime.now(timezone.utc)｜真缺时区→补声明")
        print("  ★ 真正『补时区』要做的只有 **真缺时区 %d** 条（占 %.1f%%）"
              % (tot["真缺时区"], 100.0 * tot["真缺时区"] / bad))
    if show_samples:
        for f in samples:
            for k in ("带微秒无tz", "真缺时区"):
                if samples[f][k]:
                    print("     例 %s.%s = %r" % (f, k, samples[f][k]))
    return tot


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=DEFAULT_FILE)
    ap.add_argument("--fields", default=",".join(DEFAULT_FIELDS))
    ap.add_argument("--delta", type=int, default=0, help="额外给末 N 行的增量分解")
    ap.add_argument("--samples", action="store_true")
    a = ap.parse_args()
    path = a.file if os.path.isabs(a.file) else os.path.join(ROOT, a.file)
    if not os.path.isfile(path):
        print("[2] 找不到 %s" % path)
        return 2
    fields = [x.strip() for x in a.fields.split(",") if x.strip()]
    rows = []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            rows.append(None)
    print("域 %s｜**%d 行**｜字段 %s" % (a.file, len(rows), ",".join(fields)))
    print()
    per, samples = scan(rows, fields)
    report("全量分解", per, samples, a.samples)

    if a.delta > 0:
        tail = rows[-a.delta:]
        print()
        dper, dsamples = scan(tail, fields)
        d = report("增量分解（末 %d 行）" % a.delta, dper, dsamples, a.samples)
        # ★ 增量的分母：这些行里到底有没有该字段
        have = collections.Counter()
        for r in tail:
            if not isinstance(r, dict):
                continue
            for f in fields:
                if r.get(f) not in (None, ""):
                    have[f] += 1
        print()
        print("  ★ 增量的分母（否则『增量 0』可能只是『没机会坏』）：")
        for f in fields:
            print("     末 %d 行里带 %-12s 的 = %d 行" % (a.delta, f, have[f]))
        if sum(have.values()) == 0:
            print("     ⇒ **这些新增行完全没有该字段 ⇒ 增量 0 不能推出「缺陷已停止产生」**")
        else:
            print("     ⇒ 新增行确实带该字段 ⇒ 增量 0 可以解读为「该类缺陷本轮未新增」")
    return 0


if __name__ == "__main__":
    sys.exit(main())
