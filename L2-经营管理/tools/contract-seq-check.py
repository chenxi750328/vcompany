#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件编号序列检查 —— §9.776 四 说「794 条的编号顺序没有一条机制在守它」。
本脚本就是那条机制：编号断号/重号/倒序 ⇒ 非零退出。

用法：python3 tools/contract-seq-check.py [--file <path>] [--quiet]
退出码：0 全通过｜1 有坏项｜2 文件不存在
"""
import sys, re, io, os

DEFAULT = "reports/predicates/判据件契约_V1.md"
PAT = re.compile(r"^### (9\.(\d+))\b")

def main(argv):
    path = DEFAULT
    quiet = False
    i = 1
    while i < len(argv):
        if argv[i] == "--file" and i + 1 < len(argv):
            path = argv[i + 1]; i += 2
        elif argv[i] == "--quiet":
            quiet = True; i += 1
        else:
            i += 1
    if not os.path.exists(path):
        print("E_NOFILE %s" % path); return 2
    nums = []
    for line in io.open(path, encoding="utf-8"):
        m = PAT.match(line)
        if m:
            nums.append((m.group(1), int(m.group(2))))
    if not nums:
        print("E_EMPTY 没读到任何 ### 9.N 标题"); return 1
    bad = []
    seen = {}
    for label, n in nums:
        if n in seen:
            bad.append("DUP   %s 重号（首次 %s）" % (label, seen[n]))
        else:
            seen[n] = label
    for k in range(1, len(nums)):
        prev = nums[k - 1][1]; cur = nums[k][1]
        if cur != prev + 1:
            if cur == prev:
                continue
            bad.append("GAP   %s 之后是 %s（跳到 %+d）" % (nums[k-1][0], nums[k][0], cur - prev))
    total = len(nums)
    lo = min(n for _, n in nums); hi = max(n for _, n in nums)
    if not quiet:
        print("  域: %s" % path)
        print("  条目: %d｜范围 §9.%d–§9.%d｜应为 %d 条" % (total, lo, hi, hi - lo + 1))
        print("  坏项: %d" % len(bad))
        for b in bad[:20]:
            print("    " + b)
        if len(bad) > 20:
            print("    …（还有 %d 条）" % (len(bad) - 20))
        print("  通过: %s" % ("YES" if not bad else "NO"))
    return 0 if not bad else 1

if __name__ == "__main__":
    sys.exit(main(sys.argv))
