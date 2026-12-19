#!/usr/bin/env python3
"""gen-exe-reuse-annotation.py — TSK-DEL-0954/T7：存量 EXE 复用 id 标注册生成器。

背景（CCB-20261210 §1.2.2④）：2026-11-27 事故中 TSK-EXE-20261127-001..007 被两批
裁决复用，末行胜把不同裁决的执行卡互相覆盖。台账 append-only 红线 ⇒ **存量不重写**，
本工具把复用 id 逐条落成标注册（处置=标注），新建侧的硬校验在
tools/ruling-to-task.py find_id_collisions（同 id 不同裁决 ⇒ 拒建）。

口径与 reports/ccb/_repro-CCB-20261129-CLOSURE-FIELDS.py 一致（口径A）：
  复用 id = 同一 TSK-EXE-* id 的多行里，标题能解析出 ≥2 个不同裁决号
  （TSK-(DEC|DEL|GRV)-…）。生成器同时带上各行真实 dedup_key/source_ruling（更精确）。

输出：reports/ccb/exe-id-reuse-annotation.jsonl（可重复生成，内容幂等；时间戳除外）
用法：python3 tools/gen-exe-reuse-annotation.py [--registry PATH] [--out PATH]
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys
from datetime import datetime, timezone, timedelta

ROOT = "/home/cx/dptest"
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data/task-registry.jsonl")
OUT_DEFAULT = os.path.join(ROOT, "reports/ccb/exe-id-reuse-annotation.jsonl")
TZ = timezone(timedelta(hours=8))
RX_RULING = re.compile(r"(TSK-(?:DEC|DEL|GRV)-[0-9A-Za-z\-]+)")


def load_rows(path):
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def find_reused(rows):
    """口径A（与 repro 脚本一致）：返回 {id: {"rulings": [...], "rows": [行摘要…]}}。"""
    by_id_titles = collections.defaultdict(set)   # 口径A：标题解析裁决号
    rows_by_id = collections.defaultdict(list)
    for d in rows:
        if not isinstance(d, dict):
            continue
        _id = str(d.get("id") or "")
        if not _id.startswith("TSK-EXE-"):
            continue
        t = re.sub(r"\s+", " ", d.get("title") or "")[:120]
        rows_by_id[_id].append(d)
        m = RX_RULING.search(t)
        if m:
            by_id_titles[_id].add(m.group(1))
    out = {}
    for _id, rulings in by_id_titles.items():
        if len(rulings) < 2:
            continue
        rows_summary = []
        for r in rows_by_id[_id]:
            rows_summary.append({
                "dedup_key": str(r.get("dedup_key") or ""),
                "source_ruling": str(r.get("source_ruling") or ""),
                "status": str(r.get("status") or ""),
                "created_ts": str(r.get("created_ts") or ""),
                "title": re.sub(r"\s+", " ", str(r.get("title") or ""))[:80],
            })
        out[_id] = {"rulings": sorted(rulings), "rows": rows_summary}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", default=REGISTRY)
    ap.add_argument("--out", default=OUT_DEFAULT)
    a = ap.parse_args()
    rows = load_rows(a.registry)
    reused = find_reused(rows)
    now = datetime.now(TZ).isoformat(timespec="seconds")
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    tmp = a.out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for _id in sorted(reused):
            info = reused[_id]
            rec = {
                "id": _id,
                "disposition": "标注",
                "rewrite": False,
                "requires_president_for_rewrite": True,
                "rulings_in_titles": info["rulings"],
                "rows": info["rows"],
                "reason": ("同 id 被多个裁决复用（2026-11-27 撞号事故），末行胜已互相覆盖；"
                           "存量 append-only 不重写，重写需另上台总裁批。"
                           "新建侧已加硬校验 ruling-to-task.py find_id_collisions（TSK-DEL-0954/T7）。"),
                "generated_at": now,
                "task": "TSK-DEL-0954",
            }
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    os.replace(tmp, a.out)
    print("[gen] EXE 复用 id 标注：%d 条 → %s" % (len(reused), a.out))
    # 自证：条数 == 口径A 复用 id 数（重读输出文件核对，防半截写）
    back = [json.loads(l) for l in open(a.out, encoding="utf-8") if l.strip()]
    assert len(back) == len(reused), "输出行数与复用 id 数不一致"
    assert all(r["disposition"] == "标注" and r["rewrite"] is False for r in back)
    return 0


if __name__ == "__main__":
    sys.exit(main())