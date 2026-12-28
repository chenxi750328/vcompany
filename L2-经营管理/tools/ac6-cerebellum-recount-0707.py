#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0707 AC6 复算（只读，可粘贴执行）。

口径（必须写清，因为"空巡被发出"这句话在旧日志面上**不可判**）：
  · 巡检轮次  = cerebellum.log 中 `quiet (no events)` 行数（无事发生的轮）
  · 空巡被拦住 = cerebellum.log 中 `suppressed noop` 行数（判为空巡并拦下）
  · notify 次数 = cerebellum.log 中 `notify` 行数（发出面）
  · 空巡被发出 = **需要每条 notify 的 digest 内容**。2026-11-29T12:3x 之前没有这个留痕
                ⇒ 窗口在 12:3x 之前时该值 = 「不可判」，不是 0。
                2026-11-29T12:3x 之后 notify 行自带 `kind=empty|real` ⇒ 直接数 kind=empty。
用法：
  python3 tools/ac6-cerebellum-recount-0707.py                 # 默认：修复时刻 → 现在
  python3 tools/ac6-cerebellum-recount-0707.py --start <ts> --end <ts>
"""
import argparse
import collections
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(BASE, "reports", "cerebellum.log")
FIX_AT = "2026-11-29T04:54:14"
TRACE_SINCE = "2026-11-29T12:31:00"      # emit_kind 落盘之后


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=FIX_AT)
    ap.add_argument("--end", default="")
    a = ap.parse_args()
    # VP 裁定（2026-11-30）：生产窗口声明必须显式给 --end；缺省 ⇒ undecidable + rc=4
    if not a.end:
        print("判定：**不可判（rc=4）** —— --end 缺省，窗口上界为开区间 9999，域不符题意。")
        print("    任何生产窗口声明都必须显式给 --end（ac7m-00-说明.md §八）。")
        print(json.dumps({"idle_verdict": "undecidable", "rc": 4,
                          "reason": "--end missing, open interval not a production window"}, ensure_ascii=False))
        return 4
    end = a.end
    c = collections.Counter()
    for ln in open(LOG, encoding="utf-8", errors="ignore"):
        m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", ln)
        if not m:
            continue
        ts = m.group(1)
        if not (a.start <= ts <= end):
            continue
        h = ln.split(None, 1)[1] if len(ln.split(None, 1)) > 1 else ""
        if h.startswith("quiet (no events)"):
            c["patrol_rounds"] += 1
        elif h.startswith("suppressed noop"):
            c["suppressed"] += 1
        elif h.startswith("notify"):
            c["notify"] += 1
            if "kind=empty" in h:
                c["emitted_empty"] += 1
            elif "kind=real" in h:
                c["emitted_real"] += 1
            else:
                c["notify_without_trace"] += 1
    print("窗口 %s ~ %s ｜ 域 reports/cerebellum.log" % (a.start, end))
    print("  巡检轮次（无事发生的轮）quiet = %d" % c["patrol_rounds"])
    print("  空巡被拦住 suppressed noop   = %d" % c["suppressed"])
    print("  发出 notify                  = %d" % c["notify"])
    print("  ├ 其中 kind=empty（空巡被发出）= %d" % c["emitted_empty"])
    print("  ├ 其中 kind=real （真事件）    = %d" % c["emitted_real"])
    print("  └ 无留痕（不可判，旧格式行）   = %d" % c["notify_without_trace"])
    # ★★ AC7m ②（VP 2026-11-29T12:38）：空转率改按「事件候选」计，**不按日志行计**，
    #   且三个数必须同屏：candidates=N suppressed=M notified=K。
    #   为什么：97.8% 那个数测的是"日志行数 / 真 notify"，日志行数里 45% 是同一源的每轮 noop
    #   ⇒ 指标恒 >90%，读者会以为小脑还在误报（实际是日志策略在刷行）。**两个不同的东西共用一个名字。**
    _cand = c["suppressed"] + c["notify"]
    _ratio = ("空转率 %.1f%%" % (100.0 * c["suppressed"] / _cand)) if _cand else "空转率 不可判"
    print("  ★事件候选 candidates=%d suppressed=%d notified=%d｜%s（窗口 %s ~ %s）"
          % (_cand, c["suppressed"], c["notify"], _ratio, a.start, end))
    if _cand == 0:
        print("    分母=0 ⇒ **不可判**（不是 0%、更不是通过）：窗口内没有任何事件候选。")
    # VP 裁定（2026-11-30）：守恒式必须同屏印进判据输出
    # 按类别校验：Σ(×N)_类别 + pending_类别 == total_类别
    # AC7m 相关类别 = "无实质变化"（pending-rulings 源）
    _sum_xn = 0
    _xn_count = 0
    for ln in open(LOG, encoding="utf-8", errors="ignore"):
        if "无实质变化" not in ln:
            continue
        xm = re.search(r"×(\d+)", ln)
        if xm:
            _sum_xn += int(xm.group(1))
            _xn_count += 1
    # 读合并态文件取 pending/total（取"无实质变化"类别）
    _merge_file = os.path.join(BASE, "reports", ".cerebellum-log-merge.json")
    _pending = None
    _total = None
    _reported = None
    if os.path.exists(_merge_file):
        try:
            with open(_merge_file, encoding="utf-8") as f:
                _md = json.load(f)
            for _k, _v in _md.items():
                if "无实质变化" in _k:
                    _total = _v.get("total", 0)
                    _reported = _v.get("reported", 0)
                    _pending = max(0, _total - _reported)
                    break
        except Exception:
            pass
    if _sum_xn > 0:
        if _total is not None:
            _conserved = (_sum_xn == _reported) if _reported is not None else None
            _pending_ok = (_total == _reported + _pending) if (_reported is not None) else None
            print("  ★守恒式 Σ(×N)=%d vs reported=%d ⇒ %s｜total=%d = reported(%d) + pending(%d) ⇒ %s"
                  % (_sum_xn, _reported,
                     "✓" if _conserved else "✗ **不守恒（判红）**" if _conserved is not None else "不可判",
                     _total, _reported or 0, _pending or 0,
                     "✓" if _pending_ok else "✗" if _pending_ok is not None else "不可判"))
        else:
            print("  ★守恒式 Σ(×N)=%d（合并态文件不可读，reported/total 不可判）" % _sum_xn)
    else:
        print("  ★守恒式：全量日志无「无实质变化」×N 行，守恒式不适用")
    if c["notify_without_trace"] and a.start < TRACE_SINCE:
        print("\n判定：**不可判（rc=4）** —— 窗口跨过 %s，其中 %d 条 notify 无 digest 留痕，"
              "『空巡被发出』数不出来。不可判 ≠ 0。" % (TRACE_SINCE, c["notify_without_trace"]))
        return 4
    _conservation = {"sum_xn": _sum_xn, "xn_count": _xn_count,
                     "pending": _pending, "total": _total,
                     "conserved": (_sum_xn + _pending == _total) if (_pending is not None and _total is not None and _sum_xn > 0) else None}
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "window": [a.start, end], "candidates": _cand, "suppressed": c["suppressed"],
                      "notified": c["notify"], "emitted_empty": c["emitted_empty"],
                      "emitted_real": c["emitted_real"], "patrol_rounds": c["patrol_rounds"],
                      "idle_ratio": (round(100.0 * c["suppressed"] / _cand, 1) if _cand else None),
                      "conservation": _conservation,
                      "idle_verdict": ("undecidable" if not _cand else ("pass" if c["emitted_empty"] == 0 else "fail")),
                      "rc": 0}, ensure_ascii=False))
    print("\n判定：空巡被发出 = %d ⇒ %s" % (c["emitted_empty"],
          "AC6 通过" if c["emitted_empty"] == 0 else "**AC6 判红**"))
    return 0 if c["emitted_empty"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
