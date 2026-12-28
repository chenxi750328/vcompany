#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""版本快照保留策略（VP 2026-11-29 13:0x 定，infra 范围，不上台）。

策略（真源：VP 回执 chat-20261129-115811-ae28eb §四）：
  写侧  ①  sha256 与上一份相同 ⇒ 不写（本工具不负责，见 auto-president-todo.py 的 write_snapshot）
        ②  每类 ≤1 份/小时（限流）
  保留  ③  最近 24h：每小时留最后一份
        ④  最近 30 天：每天留最后一份（当日最后一份）
        ⑤  其余删
  收敛  ⑥  2847 → 目标 ≤54 份/类

纪律：
  - **默认只算不删**（--plan）。要删必须 --apply --expect-freed <plan 报的字节数>，
    字节数与计划不符 ⇒ 拒绝执行（防止"我算的和删的不是一批"）。
  - 只碰 reports/version-audit/*-backup-YYYYMMDDTHHMMSS.json；其余文件一律不碰。
  - 判据读数：0=无事可做 / 3=有可删（FINDINGS，处置人=保留策略）/ 4=不可判 / 1=自身坏
"""
import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.environ.get("VA_RETENTION_DIR") or os.path.join(BASE, "reports", "version-audit")
# ★ VA_RETENTION_DIR 只给判据演练用：判据绝不许把 --apply 指向生产目录（那是不可逆操作）。
#   第一版判据就是拿生产目录试 --apply，靠"守卫先拒"才没删东西 —— 那是运气，不是设计。
NAME_RE = re.compile(r"^(?P<cls>.+)-backup-(?P<ts>\d{8}T\d{6})\.json$")


def scan():
    out = defaultdict(list)
    skipped = []
    for fn in sorted(os.listdir(DIR)):
        p = os.path.join(DIR, fn)
        if not os.path.isfile(p):
            continue
        m = NAME_RE.match(fn)
        if not m:
            skipped.append(fn)
            continue
        try:
            ts = datetime.strptime(m.group("ts"), "%Y%m%dT%H%M%S")
        except ValueError:
            skipped.append(fn)
            continue
        out[m.group("cls")].append({"path": p, "name": fn, "ts": ts,
                                    "size": os.path.getsize(p)})
    return out, skipped


def plan_class(items, now):
    """返回 (keep, delete)。keep/delete 都是 item 列表。"""
    items = sorted(items, key=lambda x: x["ts"])
    keep, delete = [], []
    by_hour = defaultdict(list)
    by_day = defaultdict(list)
    for it in items:
        age = now - it["ts"]
        if age <= timedelta(hours=24):
            by_hour[it["ts"].strftime("%Y%m%dT%H")].append(it)
        elif age <= timedelta(days=30):
            by_day[it["ts"].strftime("%Y%m%d")].append(it)
        else:
            delete.append(it)
    for bucket in (by_hour, by_day):
        for _k, lst in bucket.items():
            lst.sort(key=lambda x: x["ts"])
            keep.append(lst[-1])          # 该桶最后一份
            delete.extend(lst[:-1])
    return sorted(keep, key=lambda x: x["ts"]), sorted(delete, key=lambda x: x["ts"])


def build_plan(now=None):
    now = now or datetime.now()
    classes, skipped = scan()
    rows = []
    for cls in sorted(classes):
        keep, delete = plan_class(classes[cls], now)
        rows.append({
            "class": cls,
            "total": len(classes[cls]),
            "keep": len(keep),
            "delete": len(delete),
            "keep_bytes": sum(x["size"] for x in keep),
            "delete_bytes": sum(x["size"] for x in delete),
            "_keep": keep, "_delete": delete,
        })
    total = sum(r["total"] for r in rows)
    kept = sum(r["keep"] for r in rows)
    dele = sum(r["delete"] for r in rows)
    freed = sum(r["delete_bytes"] for r in rows)
    return {"rows": rows, "total": total, "keep": kept, "delete": dele,
            "freed_bytes": freed, "skipped": skipped,
            "bucket_sum": {"keep": kept, "delete": dele, "total": total,
                           "ok": kept + dele == total}}


def human(p):
    L = []
    L.append("== 版本快照保留计划（只算不删）==")
    L.append("%-24s %6s %6s %6s %10s %10s" % ("类", "总数", "保留", "删除", "保留MB", "释放MB"))
    for r in p["rows"]:
        L.append("%-24s %6d %6d %6d %10.1f %10.1f" % (
            r["class"], r["total"], r["keep"], r["delete"],
            r["keep_bytes"] / 1e6, r["delete_bytes"] / 1e6))
    L.append("-" * 70)
    L.append("%-24s %6d %6d %6d %10s %10.1f" % (
        "合计", p["total"], p["keep"], p["delete"], "", p["freed_bytes"] / 1e9 * 1000))
    bs = p["bucket_sum"]
    L.append("分格核对：保留 %d + 删除 %d = %d（总数）⇒ %s"
             % (bs["keep"], bs["delete"], bs["total"], "对得上" if bs["ok"] else "★对不上"))
    if p["skipped"]:
        L.append("非本策略管辖（不动）：%d 份，例：%s"
                 % (len(p["skipped"]), ", ".join(p["skipped"][:3])))
    L.append("目标：≤54 份/类（24h 每小时 1 + 30 天每天 1）")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="版本快照保留策略（默认只算不删）")
    ap.add_argument("--plan", action="store_true", help="只输出计数表（默认行为）")
    ap.add_argument("--apply", action="store_true", help="真删（必须同时给 --expect-freed）")
    ap.add_argument("--expect-freed", type=int, default=None,
                    help="plan 报的释放字节数；不一致就拒删")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    p = build_plan()
    if a.json:
        slim = {k: v for k, v in p.items() if k != "rows"}
        slim["rows"] = [{k: v for k, v in r.items() if not k.startswith("_")} for r in p["rows"]]
        print(json.dumps(slim, ensure_ascii=False))
    else:
        print(human(p))

    if not a.apply:
        return 3 if p["delete"] else 0
    # ---- 真删 ----
    if a.expect_freed is None:
        print("\n[拒绝] --apply 必须给 --expect-freed <字节数>（= 上表『合计 释放』×1e9 再换算；"
              "对不上就说明我算的和要删的不是一批）", file=sys.stderr)
        return 1
    if a.expect_freed != p["freed_bytes"]:
        print("\n[拒绝] 计划释放 %d 字节 ≠ --expect-freed %d 字节：先重算表，再删"
              % (p["freed_bytes"], a.expect_freed), file=sys.stderr)
        return 1
    if p["bucket_sum"]["keep"] + p["bucket_sum"]["delete"] != p["total"]:
        print("\n[拒绝] 分格对不上（保留+删除≠总数），不许删", file=sys.stderr)
        return 1
    n = 0
    for r in p["rows"]:
        for it in r["_delete"]:
            os.unlink(it["path"])
            n += 1
    print("\n已删除 %d 份，释放 %.1f MB" % (n, p["freed_bytes"] / 1e6))
    return 0


if __name__ == "__main__":
    sys.exit(main())
