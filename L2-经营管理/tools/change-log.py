#!/usr/bin/env python3
"""change-log.py —— 变更台账（append-only，flock 串行）

用途：改共享文件前/后落一条，谁改了什么、为什么、怎么回退、影响到谁。

用法：
  python3 tools/change-log.py --add --by chenxiaojiu --seat VP \
     --kind config --files a,b --why "..." --revert "cp a.bak-xxx a" --affects "0.2 上的 main/DP"
  python3 tools/change-log.py --add --status pending ...      # 改之前先记
  python3 tools/change-log.py --list 10
"""
import argparse
import fcntl
import json
import os
import sys
import time

LEDGER = "/home/cx/dptest/reports/change-ledger.jsonl"
LOCK = LEDGER + ".lock"


def append(entry: dict) -> None:
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    with open(LOCK, "a+") as lk:
        fcntl.flock(lk.fileno(), fcntl.LOCK_EX)
        try:
            with open(LEDGER, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
        finally:
            fcntl.flock(lk.fileno(), fcntl.LOCK_UN)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--add", action="store_true")
    ap.add_argument("--list", type=int, default=0)
    ap.add_argument("--by", default="")
    ap.add_argument("--seat", default="")
    ap.add_argument("--kind", default="", help="config/code/data/service/memory/doc/tool")
    ap.add_argument("--files", default="", help="逗号分隔")
    ap.add_argument("--why", default="")
    ap.add_argument("--revert", default="", help="回退命令或备份路径")
    ap.add_argument("--affects", default="", help="受影响对象（会话/服务/AG）")
    ap.add_argument("--status", default="done", choices=["pending", "done", "reverted"])
    ap.add_argument("--ts", default="", help="可选：指定时间（回填用）")
    a = ap.parse_args()

    if a.list:
        if not os.path.exists(LEDGER):
            print("台账为空")
            return 0
        rows = [json.loads(l) for l in open(LEDGER, encoding="utf-8") if l.strip()]
        for r in rows[-a.list:]:
            print(f"{r.get('ts'):<20}{r.get('seat','')[:8]:<10}{r.get('kind','')[:10]:<12}"
                  f"{r.get('status',''):<10}{str(r.get('why',''))[:60]}")
        print(f"\n共 {len(rows)} 条")
        return 0

    if not a.add:
        ap.print_help()
        return 2

    entry = {
        "ts": a.ts or time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "by": a.by,
        "seat": a.seat,
        "kind": a.kind,
        "files": [x.strip() for x in a.files.split(",") if x.strip()],
        "why": a.why,
        "revert": a.revert,
        "affects": [x.strip() for x in a.affects.split(",") if x.strip()],
        "status": a.status,
    }
    append(entry)
    print("已记账:", entry["ts"], entry["kind"], entry["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
