#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""watch-dispatches.py — 过渡期人工值守：我派的单，谁动了、谁没动

背景（总裁 2026-11-23 10:2x）：
  完成通知接口还没建好，AG 干完只在会话里说 ⇒ 必须有人手工看结果。
  本工具用**便宜且不撒谎**的三个信号判"有没有动"：
    ① 台账该单 status/updated_ts（有没有状态前进）
    ② owner 会话文件 mtime（有没有产生事件 —— 比会话文本便宜，不解析内容）
    ③ outbox 回执文件是否存在（有没有落证据面）

用法：python3 tools/watch-dispatches.py [--mine chenxiaojiu] [--all]
退出码：0 全部有动作 / 1 存在"零动作"单（可接进 timer 告警）
"""
from __future__ import annotations
import argparse, datetime, glob, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESS = os.path.expanduser("~/.dsh-02/sessions")


def last_rows(path):
    rows = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("id"):
                rows[d["id"]] = d          # 同 id 后写覆盖前写（台账折叠语义）
    return rows


def roster_map():
    p = os.path.join(ROOT, "reports", "smartag-roster.json")
    m = {}
    try:
        for a in json.load(open(p, encoding="utf-8")).get("agents", []):
            if a.get("session"):
                m[a["ag"]] = a["session"]
    except Exception:
        pass
    return m


def session_mtime(sid):
    hits = glob.glob(os.path.join(SESS, "*", sid))
    if not hits:
        return None
    f = os.path.join(hits[0], "session.v4.jsonl.zstd")
    return os.path.getmtime(f) if os.path.exists(f) else os.path.getmtime(hits[0])


def fmt(ts):
    return datetime.datetime.fromtimestamp(ts).strftime("%m-%d %H:%M") if ts else "—"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mine", default="chenxiaojiu")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()

    rows = last_rows(os.path.join(ROOT, "data", "task-registry.jsonl"))
    rmap = roster_map()
    now = datetime.datetime.now().timestamp()
    live = ("open", "in_progress", "blocked", "pending")
    sel = [d for d in rows.values()
           if d.get("status") in live and (a.all or d.get("dispatcher") == a.mine)]
    sel.sort(key=lambda d: str(d.get("updated_ts") or ""))

    print(f"{'任务':<16}{'阶段':<6}{'owner':<15}{'状态':<11}{'台账更新':<12}{'会话活动':<12}{'回执':<6}判定")
    silent = 0
    for d in sel:
        tid, own = d.get("id"), str(d.get("owner_seat") or "")
        m = session_mtime(rmap.get(own, "")) if own else None
        ob = os.path.exists(os.path.join(ROOT, "data", own, "outbox", f"{tid}.json"))
        uts = str(d.get("updated_ts") or "")[:16].replace("T", " ")
        if ob:
            verdict = "已落回执"
        elif m and (now - m) < 900:
            verdict = "15min内有动作"
        elif m and (now - m) < 7200:
            verdict = "2h内动过"
        else:
            verdict = "**零动作（要人工看）**"
            silent += 1
        print(f"{tid:<16}{str(d.get('stage') or ''):<6}{own:<15}{str(d.get('status')):<11}{uts:<12}"
              f"{fmt(m):<12}{'有' if ob else '无':<6}{verdict}")
    print(f"\n共 {len(sel)} 张在途（dispatcher={a.mine}）｜零动作 {silent}")
    return 0 if silent == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
