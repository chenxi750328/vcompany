#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""patrol-ledger.py — S0-5a 的唯一监控台账（每轮必须留「时间/看了什么/发现什么/做了什么」）。

为什么（STEP0 判据 S0-5a 一直是「半绿」）：
  痕迹是有的，但散在 reports/fake-busy-patrol.json、会话记忆、commit message 里。
  散 = 不可判：想知道「今天到底巡了几轮、每轮看见什么」，得人去翻四个地方拼。
  拼不出来的东西等于没有 —— 这就是 S0-5a 半绿的原因。

本台账的四字段是本判据的全部内容，缺一条该行就作废（不是"下次补上"）：
  ts        什么时候巡的（自动，不许手填）
  looked    看了什么（**具体对象**：哪个接口/哪个文件/哪个单元；不许写"检查了系统"）
  found     发现什么（没发现也要写"无异常"并说明看了哪几项——空着和"没问题"是两件事）
  did       做了什么（没做动作也要写"无需动作"；有动作要能追到 commit/工单/命令）

用法：
  python3 tools/patrol-ledger.py --append --looked "…" --found "…" --did "…"
  python3 tools/patrol-ledger.py --check [--max-gap 180]
退出码：--check 0 绿 / 1 红（缺字段或超节拍）/ 2 自故障；--append 0 成功 / 2 参数不全
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.environ.get("PATROL_LEDGER") or os.path.join(ROOT, "data", "monitor", "patrol.jsonl")
DEFAULT_MAX_GAP = 180          # 分钟：2h 巡视 + 1h 余量（超余量才红，避免刚好卡点误判）
FIELDS = ("ts", "looked", "found", "did")


def now_iso():
    return datetime.now().astimezone().isoformat()


def read_rows(path=None):
    path = path or LEDGER
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                rows.append({"_corrupt": line[:120]})
    return rows


def judge(rows, max_gap=DEFAULT_MAX_GAP, now=None):
    """纯函数：返回 (verdict, why, detail)。

    verdict ∈ green / red；red 的 why ∈ no_ledger / empty / missing_field / stale / corrupt。
    ★ 判定与写入分离：本函数不写任何文件，避免"自己盖新鲜章再判自己"。
    """
    now = now or datetime.now().astimezone()
    if not rows:
        return "red", "no_ledger", {"path": LEDGER, "max_gap_min": max_gap}
    last = rows[-1]
    if last.get("_corrupt"):
        return "red", "corrupt", {"line": last["_corrupt"]}
    missing = [k for k in FIELDS if not str(last.get(k) or "").strip()]
    if missing:
        return "red", "missing_field", {"missing": missing, "ts": last.get("ts")}
    try:
        ts = datetime.fromisoformat(str(last["ts"]))
    except Exception:
        return "red", "corrupt", {"bad_ts": last.get("ts")}
    if ts.tzinfo is None:
        ts = ts.astimezone()
    age_min = round((now - ts).total_seconds() / 60.0, 1)
    if age_min > max_gap:
        return "red", "stale", {"age_min": age_min, "max_gap_min": max_gap, "last_ts": last["ts"]}
    return "green", "ok", {"age_min": age_min, "max_gap_min": max_gap, "last_ts": last["ts"],
                           "rounds": len(rows)}


def weakest_fields(rows, limit=5):
    """全表体检：有多少行缺字段（不只最后一行）。缺字段的行按判据"作废"，但不删。"""
    bad = []
    for i, r in enumerate(rows):
        miss = [k for k in FIELDS if not str(r.get(k) or "").strip()]
        if miss:
            bad.append({"row": i, "missing": miss, "ts": r.get("ts")})
    return bad[:limit], len(bad)


def main():
    ap = argparse.ArgumentParser(description="S0-5a 唯一监控台账")
    ap.add_argument("--append", action="store_true")
    ap.add_argument("--looked", default="")
    ap.add_argument("--found", default="")
    ap.add_argument("--did", default="")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--max-gap", type=int, default=DEFAULT_MAX_GAP)
    ap.add_argument("--show", type=int, default=0, help="打印最近 N 轮")
    a = ap.parse_args()

    if a.append:
        miss = [k for k, v in (("looked", a.looked), ("found", a.found), ("did", a.did))
                if not str(v).strip()]
        if miss:
            print(json.dumps({"ok": False, "reason": "E_FIELD_REQUIRED", "missing": miss,
                              "message": "S0-5a 要求每轮四字段齐全：ts/looked/found/did（空着不算巡过）"},
                             ensure_ascii=False))
            return 2
        row = {"ts": now_iso(), "looked": a.looked.strip(), "found": a.found.strip(),
               "did": a.did.strip(), "by": os.environ.get("DSH_SESSION_ID", "").strip() or "(unknown)"}
        os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
        with open(LEDGER, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(json.dumps({"ok": True, "appended": LEDGER, "row": row}, ensure_ascii=False))
        return 0

    if a.show:
        for r in read_rows()[-a.show:]:
            print(json.dumps(r, ensure_ascii=False))

    rows = read_rows()
    verdict, why, detail = judge(rows, max_gap=a.max_gap)
    bad, nbad = weakest_fields(rows)
    icon = "🟢" if verdict == "green" else "🔴"
    print(f"{icon} S0-5a 监控台账：{verdict}（{why}）｜{json.dumps(detail, ensure_ascii=False)}")
    if nbad:
        print(f"⚠️ 有 {nbad} 行缺字段（按判据作废，不删）：{json.dumps(bad, ensure_ascii=False)}")
    if not a.check:
        return 0
    return 0 if verdict == "green" else 1


if __name__ == "__main__":
    sys.exit(main())
