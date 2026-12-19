#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
concurrency-2proc-minimal.py — WO-REV-并发写安全 最小复算：两进程同时 append 写同一文件，是否丢写。

动机：不依赖插件的「真实写路径」，用最小 O_APPEND 单行 append 复现 index.js:339
      `appendFileSync(path, JSON.stringify(op)+'\n')` 的底层语义，独立验证「单行单 syscall append 是否原子」。

判据（对照 R-COG-17 C1/C2/C3）：
  C1  行数 = 2*N（丢行=0）
  C2  重复行 = 0
  C3  每行 json.loads 通过（坏行=0）

用法：
  python3 tools/cog-rev/concurrency-2proc-minimal.py [N]

退出码：0 = 无丢写/无坏行/无重行；1 = 任一判据不成立
"""
import json
import multiprocessing as mp
import os
import sys
import tempfile
from collections import Counter


def writer(path: str, tag: str, n: int):
    # 等价 index.js:339 appendFileSync(path, JSON.stringify(op)+'\n')：单行一次 O_APPEND write
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    for i in range(n):
        line = json.dumps({"tag": tag, "i": i, "payload": "x" * 200}) + "\n"
        os.write(fd, line.encode())  # 单次 write syscall
    os.close(fd)


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    d = tempfile.mkdtemp(prefix="cx-cw-min-")
    path = os.path.join(d, "shared.jsonl")
    procs = [mp.Process(target=writer, args=(path, f"p{k}", n)) for k in range(2)]
    for p in procs:
        p.start()
    for p in procs:
        p.join()

    with open(path, encoding="utf-8") as f:
        lines = [ln for ln in f.read().split("\n") if ln.strip()]
    total = len(lines)
    bad = 0
    for ln in lines:
        try:
            json.loads(ln)
        except Exception:
            bad += 1
    dup = total - len(set(lines))
    by_tag = dict(Counter(json.loads(ln)["tag"] for ln in lines))

    lost = 2 * n - total
    print(f"expect={2*n} actual={total} lost={lost} bad={bad} dup={dup} by_tag={by_tag}")
    print("RESULT " + json.dumps({
        "expect": 2 * n, "actual": total, "lost": lost, "bad": bad, "dup": dup, "by_tag": by_tag,
    }))
    os.unlink(path)
    os.rmdir(d)
    sys.exit(0 if (lost == 0 and bad == 0 and dup == 0) else 1)


if __name__ == "__main__":
    main()
